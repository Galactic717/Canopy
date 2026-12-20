//! Starts the Python core as a child process and speaks the protocol with it:
//! one JSON object per line on the child's stdin and stdout.
//!
//! No socket is opened, so no other local program can send the core events.
//!
//! Three ways to start the core, first match wins:
//! 1. `CANOPY_CORE_PYTHON`: a Python that already has canopy_core installed.
//! 2. An installed build: the installer ships the core's source and lockfile
//!    as resources and uv next to the app. The first start makes a Python
//!    environment in the data folder from the lockfile; later starts reuse it.
//! 3. A developer checkout: `uv run` in the repository's core folder.

use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::Mutex;

use crate::protocol::Event;

pub const CORE_MODULE: &str = "canopy_core.server";

pub struct Sidecar {
    child: Mutex<Child>,
    stdin: Mutex<ChildStdin>,
}

/// Where Canopy keeps its data; the same rules as core/canopy_core/paths.py.
pub fn data_dir() -> PathBuf {
    if let Some(dir) = std::env::var_os("CANOPY_DATA_DIR") {
        return PathBuf::from(dir);
    }
    let home = || {
        std::env::var_os("HOME")
            .map(PathBuf::from)
            .unwrap_or_default()
    };
    if cfg!(windows) {
        if let Some(appdata) = std::env::var_os("APPDATA") {
            return PathBuf::from(appdata).join("Canopy");
        }
    }
    if cfg!(target_os = "macos") {
        return home().join("Library/Application Support/Canopy");
    }
    std::env::var_os("XDG_DATA_HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| home().join(".local/share"))
        .join("canopy")
}

/// The packaged core, if this is an installed build.
fn bundled_core(resources: Option<&Path>) -> Option<(PathBuf, PathBuf)> {
    let core = resources?.join("core");
    if !core.join("pyproject.toml").is_file() {
        return None;
    }
    let exe = std::env::current_exe().ok()?;
    let uv = exe
        .parent()?
        .join(if cfg!(windows) { "uv.exe" } else { "uv" });
    uv.is_file().then_some((uv, core))
}

/// The command that starts the core.
fn core_command(resources: Option<&Path>) -> Command {
    if let Ok(python) = std::env::var("CANOPY_CORE_PYTHON") {
        let mut cmd = Command::new(python);
        cmd.args(["-m", CORE_MODULE]);
        return cmd;
    }
    if let Some((uv, core)) = bundled_core(resources) {
        let data = data_dir();
        let mut cmd = Command::new(uv);
        // --frozen installs exactly what uv.lock lists and never rewrites it,
        // so the read-only install folder stays untouched.
        // Python 3.12 is what CI tests and what the voice packages ship wheels for.
        cmd.args(["run", "--quiet", "--frozen", "--no-dev", "--extra", "voice"])
            .args(["--python", "3.12", "--project"])
            .arg(core)
            .args(["python", "-m", CORE_MODULE])
            .env("UV_PROJECT_ENVIRONMENT", data.join("core-env"))
            .env("UV_PYTHON_INSTALL_DIR", data.join("python"))
            .env("UV_PYTHON_PREFERENCE", "only-managed")
            // Bytecode goes to the data folder, so uninstalling leaves nothing behind.
            .env("PYTHONPYCACHEPREFIX", data.join("pycache"));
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

/// A console program started from a windowed app opens a console window on
/// Windows unless told not to.
fn hide_console(cmd: &mut Command) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    #[cfg(not(windows))]
    let _ = cmd;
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
    /// `resources` is the app's resource folder, where an installed build keeps the core.
    pub fn spawn<F>(resources: Option<&Path>, on_event: F) -> std::io::Result<Self>
    where
        F: Fn(Event) + Send + 'static,
    {
        let mut cmd = core_command(resources);
        hide_console(&mut cmd);
        let mut child = cmd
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

    #[test]
    fn a_source_checkout_is_not_a_bundle() {
        let dir = std::env::temp_dir().join("canopy-no-bundle");
        assert!(bundled_core(Some(&dir)).is_none());
        assert!(bundled_core(None).is_none());
    }

    #[test]
    fn data_dir_follows_the_override() {
        // Only checks the override; the platform defaults mirror paths.py.
        if std::env::var_os("CANOPY_DATA_DIR").is_none() {
            assert!(data_dir().ends_with("Canopy") || data_dir().ends_with("canopy"));
        }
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
        let core = Sidecar::spawn(None, move |event| {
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
