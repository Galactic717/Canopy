//! The only place that turns an action into real input.
//!
//! This is the second line of defence. The Python core already decided the
//! risk level, but the executor does not trust it: it keeps its own deny-list
//! and refuses a sensitive-looking action unless the user confirmed that exact
//! action id in the UI.

use std::collections::HashSet;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::input::InputDriver;
use crate::protocol::{Action, ActionKind, Target};

const FORBIDDEN_APPS: &[&str] = &[
    "credential manager",
    "windows security",
    "безпека windows",
    "defender",
    "1password",
    "bitwarden",
    "keepass",
    "lastpass",
    "dashlane",
    "keychain access",
    "passwords",
];

/// Shells and system editors, matched against the whole name.
const FORBIDDEN_EXACT_APPS: &[&str] = &[
    "cmd",
    "cmd.exe",
    "command prompt",
    "powershell",
    "powershell.exe",
    "pwsh",
    "windows powershell",
    "windows terminal",
    "wt",
    "wt.exe",
    "terminal",
    "iterm",
    "regedit",
    "registry editor",
];

const FORBIDDEN_ROLES: &[&str] = &["axsecuretextfield", "passwordbox", "password text"];

const SENSITIVE_WORDS: &[&str] = &[
    "send",
    "delete",
    "remove",
    "pay",
    "buy",
    "purchase",
    "order",
    "submit",
    "confirm",
    "transfer",
    "publish",
    "post",
    "empty trash",
    "forward",
    "share",
    "allow",
    "grant",
    "upload",
    "install",
    "надіслати",
    "відправити",
    "видалити",
    "оплатити",
    "купити",
    "замовити",
    "підтвердити",
    "переказати",
    "опублікувати",
    "переслати",
    "поділитися",
    "надати доступ",
    "дозволити",
    "встановити",
];

/// Chords that commit, destroy or reach the system. Lower-case, order-insensitive.
const SENSITIVE_CHORDS: &[&[&str]] = &[
    &["alt", "f4"],
    &["cmd", "r"],
    &["cmd", "x"],
    &["ctrl", "shift", "esc"],
    &["cmd", "backspace"],
    &["cmd", "delete"],
    &["shift", "delete"],
    &["cmd", "shift", "backspace"],
    &["cmd", "enter"],
    &["ctrl", "enter"],
];

/// Chords the agent may never press, confirmed or not.
const FORBIDDEN_CHORDS: &[&[&str]] = &[
    &["ctrl", "alt", "delete"],
    &["cmd", "alt", "escape"],
    &["cmd", "ctrl", "q"],
];

const MAX_TYPED_CHARS: usize = 2_000;

#[derive(Debug, PartialEq, Eq)]
pub enum ExecError {
    Stopped,
    Forbidden(&'static str),
    NeedsConfirmation(&'static str),
    Invalid(&'static str),
    Driver(String),
}

fn targets(action: &Action) -> impl Iterator<Item = &Target> {
    action.target.iter().chain(action.to.iter())
}

/// Same aliases as the core's policy: "cmd" is also the Windows key.
pub fn normalize_key(key: &str) -> String {
    let key = key.to_lowercase();
    match key.as_str() {
        "command" | "meta" | "super" | "win" | "windows" => "cmd".into(),
        "control" => "ctrl".into(),
        "option" | "opt" => "alt".into(),
        "return" => "enter".into(),
        "del" => "delete".into(),
        "escape" => "esc".into(),
        _ => key,
    }
}

fn chord_matches(keys: &[String], chord: &[&str]) -> bool {
    let pressed: HashSet<String> = keys.iter().map(|k| normalize_key(k)).collect();
    let wanted: HashSet<String> = chord.iter().map(|k| k.to_string()).collect();
    pressed == wanted
}

fn is_forbidden_app(name: Option<&str>) -> bool {
    name.map(|n| {
        let n = n.trim().to_lowercase();
        FORBIDDEN_EXACT_APPS.contains(&n.as_str())
            || FORBIDDEN_APPS.iter().any(|app| n.contains(app))
    })
    .unwrap_or(false)
}

/// Fixed checks that run before every action.
pub fn check(action: &Action) -> Result<bool, ExecError> {
    if is_forbidden_app(action.app.as_deref())
        || targets(action).any(|t| is_forbidden_app(t.app.as_deref()))
    {
        return Err(ExecError::Forbidden("password manager or command line"));
    }
    if targets(action).any(|t| {
        t.role
            .as_deref()
            .map(|r| FORBIDDEN_ROLES.contains(&r.to_lowercase().as_str()))
            .unwrap_or(false)
    }) {
        return Err(ExecError::Forbidden("secure text field"));
    }
    if action.kind == ActionKind::Key
        && FORBIDDEN_CHORDS
            .iter()
            .any(|c| chord_matches(&action.keys, c))
    {
        return Err(ExecError::Forbidden("system key chord"));
    }
    if let Some(text) = &action.text {
        if text.chars().count() > MAX_TYPED_CHARS {
            return Err(ExecError::Invalid("text too long"));
        }
    }

    let sensitive_chord = action.kind == ActionKind::Key
        && SENSITIVE_CHORDS
            .iter()
            .any(|c| chord_matches(&action.keys, c));
    let words: String = targets(action)
        .flat_map(|t| [t.name.as_deref(), t.role.as_deref()])
        .flatten()
        .collect::<Vec<_>>()
        .join(" ")
        .to_lowercase();
    let sensitive_target = SENSITIVE_WORDS.iter().any(|w| words.contains(w));
    Ok(sensitive_chord || sensitive_target)
}

/// Action ids the user approved in the UI. Shared so the UI can confirm
/// while the executor is busy with another action.
#[derive(Clone, Default)]
pub struct Confirmations(Arc<Mutex<HashSet<String>>>);

impl Confirmations {
    pub fn confirm(&self, action_id: &str) {
        if let Ok(mut set) = self.0.lock() {
            set.insert(action_id.to_owned());
        }
    }

    pub fn clear(&self) {
        if let Ok(mut set) = self.0.lock() {
            set.clear();
        }
    }

    /// A confirmation is used once.
    fn take(&self, action_id: &str) -> bool {
        self.0
            .lock()
            .map(|mut set| set.remove(action_id))
            .unwrap_or(false)
    }
}

pub struct Executor<D: InputDriver> {
    driver: D,
    stop: Arc<AtomicBool>,
    confirmed: Confirmations,
    /// Tells whether the focused field is a password box (None: cannot tell).
    password_probe: fn() -> Option<bool>,
}

impl<D: InputDriver> Executor<D> {
    pub fn new(driver: D, stop: Arc<AtomicBool>, confirmed: Confirmations) -> Self {
        Self {
            driver,
            stop,
            confirmed,
            password_probe: crate::a11y::focused_is_password,
        }
    }

    pub fn execute(&mut self, action: &Action) -> Result<(), ExecError> {
        if self.stop.load(Ordering::SeqCst) {
            return Err(ExecError::Stopped);
        }
        let sensitive = check(action)?;
        if sensitive && !self.confirmed.take(&action.id) {
            return Err(ExecError::NeedsConfirmation("sensitive action"));
        }
        if action.kind == ActionKind::Type && (self.password_probe)() == Some(true) {
            return Err(ExecError::Forbidden("the focused field is a password box"));
        }
        if action.kind == ActionKind::Wait {
            // Waits are cut short by a stop.
            let mut left = action.ms.unwrap_or(0) as u64;
            while left > 0 {
                if self.stop.load(Ordering::SeqCst) {
                    return Err(ExecError::Stopped);
                }
                let step = left.min(100);
                std::thread::sleep(Duration::from_millis(step));
                left -= step;
            }
            return Ok(());
        }
        self.driver.perform(action).map_err(ExecError::Driver)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[derive(Default)]
    struct Recorder(Vec<String>);

    impl InputDriver for Recorder {
        fn perform(&mut self, action: &Action) -> Result<(), String> {
            self.0.push(action.id.clone());
            Ok(())
        }
    }

    fn action(json: &str) -> Action {
        serde_json::from_str(json).unwrap()
    }

    fn executor() -> (Executor<Recorder>, Arc<AtomicBool>) {
        let stop = Arc::new(AtomicBool::new(false));
        (
            Executor::new(Recorder::default(), stop.clone(), Confirmations::default()),
            stop,
        )
    }

    #[test]
    fn plain_click_runs() {
        let (mut ex, _) = executor();
        let a = action(r#"{"id":"a1","kind":"click","target":{"x":10,"y":20}}"#);
        assert_eq!(ex.execute(&a), Ok(()));
        assert_eq!(ex.driver.0, vec!["a1"]);
    }

    #[test]
    fn password_manager_is_refused() {
        let (mut ex, _) = executor();
        let a = action(r#"{"id":"a","kind":"open_app","app":"1Password"}"#);
        assert_eq!(
            ex.execute(&a),
            Err(ExecError::Forbidden("password manager or command line"))
        );
    }

    #[test]
    fn command_lines_are_refused() {
        let (mut ex, _) = executor();
        for app in ["PowerShell", "cmd", "Windows Terminal"] {
            let a = action(&format!(r#"{{"id":"a","kind":"open_app","app":"{app}"}}"#));
            assert!(
                matches!(ex.execute(&a), Err(ExecError::Forbidden(_))),
                "{app}"
            );
        }
        let edge = action(r#"{"id":"e","kind":"open_app","app":"Microsoft Edge"}"#);
        assert_eq!(check(&edge), Ok(false));
    }

    #[test]
    fn windows_run_dialog_needs_confirmation() {
        let (mut ex, _) = executor();
        let a = action(r#"{"id":"r","kind":"key","keys":["Win","r"]}"#);
        assert!(matches!(
            ex.execute(&a),
            Err(ExecError::NeedsConfirmation(_))
        ));
    }

    #[test]
    fn secure_field_is_refused_even_when_confirmed() {
        let (mut ex, _) = executor();
        let a = action(
            r#"{"id":"a","kind":"click","target":{"role":"AXSecureTextField","name":"Password"}}"#,
        );
        ex.confirmed.confirm("a");
        assert_eq!(
            ex.execute(&a),
            Err(ExecError::Forbidden("secure text field"))
        );
    }

    #[test]
    fn sensitive_click_needs_confirmation_once() {
        let (mut ex, _) = executor();
        let a =
            action(r#"{"id":"s1","kind":"click","target":{"role":"button","name":"Надіслати"}}"#);
        assert!(matches!(
            ex.execute(&a),
            Err(ExecError::NeedsConfirmation(_))
        ));
        ex.confirmed.confirm("s1");
        assert_eq!(ex.execute(&a), Ok(()));
        assert!(matches!(
            ex.execute(&a),
            Err(ExecError::NeedsConfirmation(_))
        ));
    }

    #[test]
    fn system_chords_are_refused() {
        let (mut ex, _) = executor();
        let a = action(r#"{"id":"k","kind":"key","keys":["Ctrl","Alt","Delete"]}"#);
        assert_eq!(
            ex.execute(&a),
            Err(ExecError::Forbidden("system key chord"))
        );
    }

    #[test]
    fn waits_are_not_sent_to_the_driver() {
        let (mut ex, _) = executor();
        let a = action(r#"{"id":"w","kind":"wait","ms":20}"#);
        assert_eq!(ex.execute(&a), Ok(()));
        assert!(ex.driver.0.is_empty());
    }

    #[test]
    fn typing_into_a_password_box_is_refused() {
        let (mut ex, _) = executor();
        ex.password_probe = || Some(true);
        let a = action(r#"{"id":"t","kind":"type","text":"hunter2"}"#);
        assert!(matches!(ex.execute(&a), Err(ExecError::Forbidden(_))));
        ex.password_probe = || Some(false);
        assert_eq!(ex.execute(&a), Ok(()));
    }

    #[test]
    fn stop_blocks_everything() {
        let (mut ex, stop) = executor();
        stop.store(true, Ordering::SeqCst);
        let a = action(r#"{"id":"w","kind":"wait","ms":10}"#);
        assert_eq!(ex.execute(&a), Err(ExecError::Stopped));
    }
}
