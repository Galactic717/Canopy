//! Global hotkeys: push-to-talk and the stop key. Stage 1 wires them through
//! tauri-plugin-global-shortcut. The stop key must work even when the panel is hidden.

pub const PUSH_TO_TALK: &str = "Alt+Space";
pub const STOP: &str = "Escape";
