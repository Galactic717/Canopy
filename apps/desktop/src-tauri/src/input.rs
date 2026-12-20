//! Mouse and keyboard through enigo. Coordinates are in the space of
//! `Frame::screen` (logical points on macOS).

use std::time::Duration;

use enigo::{Axis, Button, Coordinate, Direction, Enigo, Key, Keyboard, Mouse, Settings};

use crate::protocol::{Action, ActionKind, Target};

pub trait InputDriver {
    fn perform(&mut self, action: &Action) -> Result<(), String>;
}

/// Refuses every action. Used in tests and where input is not available.
pub struct NoInput;

impl InputDriver for NoInput {
    fn perform(&mut self, _action: &Action) -> Result<(), String> {
        Err("input is not available".into())
    }
}

/// Map a key name from the protocol to an enigo key.
pub fn parse_key(name: &str) -> Result<Key, String> {
    let lower = name.to_lowercase();
    let key = match lower.as_str() {
        "cmd" | "command" | "meta" | "super" | "win" => Key::Meta,
        "ctrl" | "control" => Key::Control,
        "alt" | "option" | "opt" => Key::Alt,
        "shift" => Key::Shift,
        "enter" | "return" => Key::Return,
        "tab" => Key::Tab,
        "esc" | "escape" => Key::Escape,
        "space" => Key::Space,
        "backspace" => Key::Backspace,
        "delete" | "del" => Key::Delete,
        "up" => Key::UpArrow,
        "down" => Key::DownArrow,
        "left" => Key::LeftArrow,
        "right" => Key::RightArrow,
        "home" => Key::Home,
        "end" => Key::End,
        "pageup" => Key::PageUp,
        "pagedown" => Key::PageDown,
        "f1" => Key::F1,
        "f2" => Key::F2,
        "f3" => Key::F3,
        "f4" => Key::F4,
        "f5" => Key::F5,
        "f6" => Key::F6,
        "f7" => Key::F7,
        "f8" => Key::F8,
        "f9" => Key::F9,
        "f10" => Key::F10,
        "f11" => Key::F11,
        "f12" => Key::F12,
        _ => {
            let mut chars = lower.chars();
            match (chars.next(), chars.next()) {
                (Some(c), None) => Key::Unicode(c),
                _ => return Err(format!("unknown key: {name}")),
            }
        }
    };
    Ok(key)
}

fn is_modifier(key: &Key) -> bool {
    matches!(key, Key::Meta | Key::Control | Key::Alt | Key::Shift)
}

fn point(target: Option<&Target>) -> Result<(i32, i32), String> {
    let t = target.ok_or("action needs a target")?;
    if let (Some(x), Some(y)) = (t.x, t.y) {
        return Ok((x.round() as i32, y.round() as i32));
    }
    // An element target: find it in the foreground window right now.
    let name = t
        .name
        .as_deref()
        .ok_or("a target needs x and y, or a name")?;
    let snapshot = crate::a11y::snapshot();
    let element = crate::a11y::best_match(&snapshot.elements, t.role.as_deref(), name)
        .ok_or_else(|| format!("no element named {name:?} in the foreground window"))?;
    let (x, y) = element.center();
    Ok((x.round() as i32, y.round() as i32))
}

pub struct EnigoDriver;

impl EnigoDriver {
    fn connect() -> Result<Enigo, String> {
        let settings = Settings {
            // The setup screen asks for permissions; enigo should not pop its own prompt.
            open_prompt_to_get_permissions: false,
            ..Settings::default()
        };
        Enigo::new(&settings).map_err(|e| e.to_string())
    }
}

fn err(e: enigo::InputError) -> String {
    e.to_string()
}

impl InputDriver for EnigoDriver {
    fn perform(&mut self, action: &Action) -> Result<(), String> {
        match action.kind {
            ActionKind::Wait => {
                std::thread::sleep(Duration::from_millis(action.ms.unwrap_or(0) as u64));
                return Ok(());
            }
            // Zoom asks the core for a closer look; there is nothing to press.
            ActionKind::Zoom => return Ok(()),
            ActionKind::OpenApp => {
                return open_app(action.app.as_deref().ok_or("open_app needs app")?)
            }
            _ => {}
        }
        // A new connection per action keeps the driver Send and picks up permission changes.
        let mut enigo = Self::connect()?;
        match action.kind {
            ActionKind::Click | ActionKind::DoubleClick => {
                let (x, y) = point(action.target.as_ref())?;
                enigo.move_mouse(x, y, Coordinate::Abs).map_err(err)?;
                enigo.button(Button::Left, Direction::Click).map_err(err)?;
                if action.kind == ActionKind::DoubleClick {
                    enigo.button(Button::Left, Direction::Click).map_err(err)?;
                }
            }
            ActionKind::Type => {
                enigo
                    .text(action.text.as_deref().unwrap_or(""))
                    .map_err(err)?;
            }
            ActionKind::Key => {
                let keys = action
                    .keys
                    .iter()
                    .map(|k| parse_key(k))
                    .collect::<Result<Vec<_>, _>>()?;
                let (mods, rest): (Vec<Key>, Vec<Key>) = keys.into_iter().partition(is_modifier);
                for m in &mods {
                    enigo.key(*m, Direction::Press).map_err(err)?;
                }
                let result = rest
                    .iter()
                    .try_for_each(|k| enigo.key(*k, Direction::Click).map_err(err));
                for m in mods.iter().rev() {
                    let _ = enigo.key(*m, Direction::Release);
                }
                result?;
            }
            ActionKind::Scroll => {
                if let Some(t) = action.target.as_ref() {
                    if let (Some(x), Some(y)) = (t.x, t.y) {
                        enigo
                            .move_mouse(x.round() as i32, y.round() as i32, Coordinate::Abs)
                            .map_err(err)?;
                    }
                }
                let dy = action.dy.unwrap_or(0.0).round() as i32;
                let dx = action.dx.unwrap_or(0.0).round() as i32;
                if dy != 0 {
                    enigo.scroll(dy, Axis::Vertical).map_err(err)?;
                }
                if dx != 0 {
                    enigo.scroll(dx, Axis::Horizontal).map_err(err)?;
                }
            }
            ActionKind::Drag => {
                let (x0, y0) = point(action.target.as_ref())?;
                let (x1, y1) = point(action.to.as_ref())?;
                enigo.move_mouse(x0, y0, Coordinate::Abs).map_err(err)?;
                enigo.button(Button::Left, Direction::Press).map_err(err)?;
                std::thread::sleep(Duration::from_millis(80));
                let moved = enigo.move_mouse(x1, y1, Coordinate::Abs).map_err(err);
                std::thread::sleep(Duration::from_millis(80));
                enigo
                    .button(Button::Left, Direction::Release)
                    .map_err(err)?;
                moved?;
            }
            ActionKind::Wait | ActionKind::Zoom | ActionKind::OpenApp => unreachable!(),
        }
        Ok(())
    }
}

/// Open an application by name. The executor's deny-list has already run.
fn open_app(name: &str) -> Result<(), String> {
    let plain = !name.trim().is_empty()
        && name.len() <= 80
        && !name.starts_with('-')
        && name
            .chars()
            .all(|c| c.is_alphanumeric() || matches!(c, ' ' | '.' | '-' | '_' | '+' | '(' | ')'));
    if !plain {
        return Err("open_app takes an application name, not a path, option or command".into());
    }
    // On Windows the Start menu finds apps by the name the user sees, and no
    // shell or command line is involved.
    #[cfg(target_os = "windows")]
    {
        let mut enigo = EnigoDriver::connect()?;
        enigo.key(Key::Meta, Direction::Click).map_err(err)?;
        std::thread::sleep(Duration::from_millis(500));
        enigo.text(name).map_err(err)?;
        std::thread::sleep(Duration::from_millis(800));
        enigo.key(Key::Return, Direction::Click).map_err(err)?;
        Ok(())
    }
    #[cfg(target_os = "macos")]
    {
        let status = std::process::Command::new("/usr/bin/open")
            .arg("-a")
            .arg(name)
            .status()
            .map_err(|e| e.to_string())?;
        if status.success() {
            Ok(())
        } else {
            Err(format!("could not open {name}"))
        }
    }
    #[cfg(not(any(target_os = "macos", target_os = "windows")))]
    {
        Err("open_app is not implemented on this platform yet".into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_keys() {
        assert_eq!(parse_key("Cmd").unwrap(), Key::Meta);
        assert_eq!(parse_key("enter").unwrap(), Key::Return);
        assert_eq!(parse_key("l").unwrap(), Key::Unicode('l'));
        assert!(parse_key("hyper").is_err());
    }

    #[test]
    fn element_targets_are_not_clicked_blindly() {
        let t = Target {
            role: Some("button".into()),
            name: Some("OK".into()),
            ..Target::default()
        };
        assert!(point(Some(&t)).is_err());
    }

    #[test]
    fn open_app_rejects_paths() {
        assert!(open_app("/bin/sh").is_err());
        assert!(open_app(r"C:\Windows\System32\cmd.exe").is_err());
        assert!(open_app("notepad & calc").is_err());
        assert!(open_app("-n").is_err());
    }
}
