//! Starts the Python core as a child process and speaks the protocol with it:
//! one JSON object per line on the child's stdin and stdout.
//!
//! No socket is opened, so no other local program can send the core events.
//! Stage 0 runs the core from the source tree with uv; a bundled Python comes
//! with signed builds in stage 5.

use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::Mutex;

use crate::protocol::Event;

pub const CORE_MODULE: &str = "canopy_core.server";

pub struct Sidecar {
    child: Mutex<Child>,
    stdin: Mutex<ChildStdin>,
}

/// The command that starts the core.
///
/// `CANOPY_CORE_PYTHON` names a Python that already has canopy_core installed.
/// Otherwise the core runs from the repository with `uv run`.
fn core_command() -> Command {
    if let Ok(python) = std::env::var("CANOPY_CORE_PYTHON") {
        let mut cmd = Command::new(python);
        cmd.args(["-m", CORE_MODULE]);
        return cmd;
    }
    let core_dir = std::env::var("CANOPY_CORE_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|_| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../core"));
    let mut cmd = Command::new("uv");
    cmd.arg("run")
        .arg("--quiet")
        .arg("--project")
        .arg(core_dir)
        .args(["python", "-m", CORE_MODULE]);
    cmd
}

/// Parse one line from the core. Anything that is not a known event becomes an error event.
pub fn parse_line(line: &str) -> Option<Event> {
    let line = line.trim();
    if line.is_empty() {
        return None;
    }
    Some(serde_json::from_str(line).unwrap_or_else(|_| Event::Error {
        message: "the core sent a line that is not a known event".into(),
    }))
}

impl Sidecar {
    /// Start the core. `on_event` runs on a reader thread for every line the core writes.
    pub fn spawn<F>(on_event: F) -> std::io::Result<Self>
    where
        F: Fn(Event) + Send + 'static,
    {
        let mut child = core_command()
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()?;
        let stdin = child.stdin.take().expect("stdin is piped");
        let stdout = child.stdout.take().expect("stdout is piped");
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines() {
                let Ok(line) = line else { break };
                if let Some(event) = parse_line(&line) {
                    on_event(event);
                }
            }
            on_event(Event::Error {
                message: "the core stopped".into(),
            });
        });
        Ok(Self {
            child: Mutex::new(child),
            stdin: Mutex::new(stdin),
        })
    }

    pub fn send(&self, event: &Event) -> std::io::Result<()> {
        let mut line = serde_json::to_string(event)?;
        line.push('\n');
        let mut stdin = self.stdin.lock().expect("stdin lock");
        stdin.write_all(line.as_bytes())?;
        stdin.flush()
    }

    pub fn kill(&self) {
        if let Ok(mut child) = self.child.lock() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_core_lines() {
        assert_eq!(parse_line("  "), None);
        assert_eq!(
            parse_line(r#"{"type":"agent_say","text":"привіт"}"#),
            Some(Event::AgentSay {
                text: "привіт".into()
            })
        );
        assert!(matches!(
            parse_line(r#"{"type":"run_shell","cmd":"rm"}"#),
            Some(Event::Error { .. })
        ));
    }

    /// Starts the real core with uv and checks the first lines. Skipped where uv is missing.
    #[test]
    fn talks_to_the_real_core() {
        if std::env::var_os("CANOPY_CORE_PYTHON").is_none()
            && Command::new("uv").arg("--version").output().is_err()
        {
            eprintln!("uv not found; skipping");
            return;
        }
        let (tx, rx) = std::sync::mpsc::channel();
        let core = Sidecar::spawn(move |event| {
            let _ = tx.send(event);
        })
        .expect("core starts");
        let wait = std::time::Duration::from_secs(120);
        assert!(matches!(rx.recv_timeout(wait), Ok(Event::Ready { .. })));
        core.send(&Event::UserMessage { text: "hi".into() })
            .unwrap();
        // The core may report its voice state first.
        let got_frame_request =
            (0..5).any(|_| matches!(rx.recv_timeout(wait), Ok(Event::FrameRequest { .. })));
        assert!(got_frame_request);
        core.kill();
    }
}
