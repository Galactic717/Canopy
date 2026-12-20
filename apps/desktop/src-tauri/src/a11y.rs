//! The accessibility tree of the foreground window.
//!
//! On Windows this is UI Automation. It gives the agent real names for buttons
//! and fields (so the safety rules see "Надіслати", not a pixel), exact click
//! points, and tells the executor when the focused field is a password box.
//! Other platforms return nothing for now.

use serde::{Deserialize, Serialize};

/// Elements sent with each frame. Big pages have thousands; the model needs the visible, usable ones.
pub const MAX_ELEMENTS: usize = 80;
/// Nodes visited per snapshot, so a huge web page cannot stall a step.
pub const MAX_VISITED: usize = 1500;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Element {
    pub id: u32,
    pub role: String,
    pub name: String,
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: f64,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub focused: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub password: bool,
}

impl Element {
    pub fn center(&self) -> (f64, f64) {
        (self.x + self.width / 2.0, self.y + self.height / 2.0)
    }
}

#[derive(Debug, Clone, Default, Serialize)]
pub struct Snapshot {
    pub window: String,
    pub elements: Vec<Element>,
}

/// Role names the model may use, mapped to one canonical name.
pub fn canonical_role(role: &str) -> String {
    let r = role.to_lowercase().replace([' ', '_', '-'], "");
    match r.as_str() {
        "textbox" | "textfield" | "input" | "field" | "searchbox" => "edit".into(),
        "link" => "hyperlink".into(),
        "dropdown" | "select" => "combobox".into(),
        "tab" => "tabitem".into(),
        "checkbutton" => "checkbox".into(),
        _ => r,
    }
}

/// The element that best matches a role and a name: exact name first, then a
/// name that contains the query. Roles must match when both sides have one.
pub fn best_match<'a>(
    elements: &'a [Element],
    role: Option<&str>,
    name: &str,
) -> Option<&'a Element> {
    let name = name.trim().to_lowercase();
    if name.is_empty() {
        return None;
    }
    let role = role.map(canonical_role);
    let role_ok = |e: &Element| role.as_ref().is_none_or(|r| canonical_role(&e.role) == *r);
    elements
        .iter()
        .find(|e| role_ok(e) && e.name.to_lowercase() == name)
        .or_else(|| {
            elements
                .iter()
                .find(|e| role_ok(e) && e.name.to_lowercase().contains(&name))
        })
}

#[cfg(target_os = "windows")]
mod platform {
    use std::collections::VecDeque;

    use uiautomation::core::{UICacheRequest, UICondition};
    use uiautomation::types::{ControlType, ElementMode, TreeScope, UIProperty};
    use uiautomation::variants::Variant;
    use uiautomation::{UIAutomation, UIElement};

    use super::{Element, Snapshot, MAX_ELEMENTS, MAX_VISITED};

    const USABLE: &[ControlType] = &[
        ControlType::Button,
        ControlType::Edit,
        ControlType::Hyperlink,
        ControlType::MenuItem,
        ControlType::CheckBox,
        ControlType::RadioButton,
        ControlType::ComboBox,
        ControlType::ListItem,
        ControlType::TabItem,
        ControlType::TreeItem,
        ControlType::SplitButton,
        ControlType::Slider,
        ControlType::DataItem,
    ];

    fn top_window(a: &UIAutomation, start: UIElement) -> Result<UIElement, String> {
        let walker = a.get_control_view_walker().map_err(|e| e.to_string())?;
        let root = a.get_root_element().map_err(|e| e.to_string())?;
        let mut window = start;
        for _ in 0..64 {
            let parent = match walker.get_parent(&window) {
                Ok(p) => p,
                Err(_) => break,
            };
            if a.compare_elements(&parent, &root).unwrap_or(true) {
                break;
            }
            window = parent;
        }
        Ok(window)
    }

    /// Visible, enabled elements of the usable kinds, as one condition.
    fn usable_condition(a: &UIAutomation) -> uiautomation::Result<UICondition> {
        let mut kinds: Option<UICondition> = None;
        for kind in USABLE {
            let one = a.create_property_condition(
                UIProperty::ControlType,
                Variant::from(*kind as i32),
                None,
            )?;
            kinds = Some(match kinds {
                Some(rest) => a.create_or_condition(rest, one)?,
                None => one,
            });
        }
        let on_screen =
            a.create_property_condition(UIProperty::IsOffscreen, Variant::from(false), None)?;
        let enabled =
            a.create_property_condition(UIProperty::IsEnabled, Variant::from(true), None)?;
        let visible = a.create_and_condition(on_screen, enabled)?;
        a.create_and_condition(visible, kinds.expect("USABLE is not empty"))
    }

    /// One cross-process call: UI Automation filters the window's subtree and
    /// returns the properties we read with it. Walking the tree element by
    /// element costs several calls into the target app per element, which
    /// took seconds on large windows such as browsers.
    fn cached_elements(
        a: &UIAutomation,
        window: &UIElement,
    ) -> uiautomation::Result<Vec<UIElement>> {
        let cache: UICacheRequest = a.create_cache_request()?;
        for property in [
            UIProperty::ControlType,
            UIProperty::Name,
            UIProperty::BoundingRectangle,
            UIProperty::HasKeyboardFocus,
            UIProperty::IsPassword,
        ] {
            cache.add_property(property)?;
        }
        cache.set_element_mode(ElementMode::None)?;
        window.find_all_build_cache(TreeScope::Descendants, &usable_condition(a)?, &cache)
    }

    fn element_from_cache(el: &UIElement, id: u32) -> Option<Element> {
        let kind = el.get_cached_control_type().ok()?;
        let name = el.get_cached_name().unwrap_or_default();
        if name.trim().is_empty() && kind != ControlType::Edit {
            return None;
        }
        let r = el.get_cached_bounding_rectangle().ok()?;
        let (w, h) = (r.get_right() - r.get_left(), r.get_bottom() - r.get_top());
        if w <= 0 || h <= 0 {
            return None;
        }
        Some(Element {
            id,
            role: format!("{kind:?}").to_lowercase(),
            name: name.chars().take(80).collect(),
            x: r.get_left() as f64,
            y: r.get_top() as f64,
            width: w as f64,
            height: h as f64,
            focused: el.has_cached_keyboard_focus().unwrap_or(false),
            password: el.is_cached_password().unwrap_or(false),
        })
    }

    pub fn snapshot() -> Result<Snapshot, String> {
        let a = UIAutomation::new().map_err(|e| e.to_string())?;
        let focused = a.get_focused_element().map_err(|e| e.to_string())?;
        let window = top_window(&a, focused.clone())?;
        if let Ok(found) = cached_elements(&a, &window) {
            let mut elements = Vec::new();
            for el in &found {
                if elements.len() >= MAX_ELEMENTS {
                    break;
                }
                if let Some(e) = element_from_cache(el, elements.len() as u32 + 1) {
                    elements.push(e);
                }
            }
            return Ok(Snapshot {
                window: window.get_name().unwrap_or_default(),
                elements,
            });
        }
        // Some providers refuse cached searches; walk the tree instead.
        let walker = a.get_control_view_walker().map_err(|e| e.to_string())?;
        let mut out = Snapshot {
            window: window.get_name().unwrap_or_default(),
            elements: Vec::new(),
        };
        let mut queue = VecDeque::from([window]);
        let mut visited = 0;
        while let Some(el) = queue.pop_front() {
            visited += 1;
            if visited > MAX_VISITED || out.elements.len() >= MAX_ELEMENTS {
                break;
            }
            if let Ok(mut child) = walker.get_first_child(&el) {
                loop {
                    queue.push_back(child.clone());
                    match walker.get_next_sibling(&child) {
                        Ok(next) => child = next,
                        Err(_) => break,
                    }
                }
            }
            let Ok(kind) = el.get_control_type() else {
                continue;
            };
            if !USABLE.contains(&kind) || el.is_offscreen().unwrap_or(true) {
                continue;
            }
            if !el.is_enabled().unwrap_or(false) {
                continue;
            }
            let name = el.get_name().unwrap_or_default();
            if name.trim().is_empty() && kind != ControlType::Edit {
                continue;
            }
            let Ok(r) = el.get_bounding_rectangle() else {
                continue;
            };
            let (w, h) = (r.get_right() - r.get_left(), r.get_bottom() - r.get_top());
            if w <= 0 || h <= 0 {
                continue;
            }
            out.elements.push(Element {
                id: out.elements.len() as u32 + 1,
                role: format!("{kind:?}").to_lowercase(),
                name: name.chars().take(80).collect(),
                x: r.get_left() as f64,
                y: r.get_top() as f64,
                width: w as f64,
                height: h as f64,
                focused: a.compare_elements(&el, &focused).unwrap_or(false),
                password: el.is_password().unwrap_or(false),
            });
        }
        Ok(out)
    }

    pub fn focused_is_password() -> Option<bool> {
        let a = UIAutomation::new().ok()?;
        a.get_focused_element().ok()?.is_password().ok()
    }
}

#[cfg(not(target_os = "windows"))]
mod platform {
    use super::Snapshot;

    pub fn snapshot() -> Result<Snapshot, String> {
        Ok(Snapshot::default())
    }

    pub fn focused_is_password() -> Option<bool> {
        None
    }
}

/// Usable elements of the foreground window, in screen coordinates.
pub fn snapshot() -> Snapshot {
    platform::snapshot().unwrap_or_default()
}

/// Whether the focused element is a password box. None when it cannot be told.
pub fn focused_is_password() -> Option<bool> {
    platform::focused_is_password()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn el(id: u32, role: &str, name: &str) -> Element {
        Element {
            id,
            role: role.into(),
            name: name.into(),
            x: 10.0,
            y: 20.0,
            width: 100.0,
            height: 30.0,
            focused: false,
            password: false,
        }
    }

    #[test]
    fn matches_exact_then_partial_and_respects_roles() {
        let els = [
            el(1, "hyperlink", "Погода в Києві на тиждень"),
            el(2, "button", "Погода"),
            el(3, "edit", "Адреса й пошук"),
        ];
        assert_eq!(best_match(&els, None, "погода").unwrap().id, 2);
        assert_eq!(best_match(&els, Some("link"), "погода").unwrap().id, 1);
        assert_eq!(best_match(&els, Some("textbox"), "адреса").unwrap().id, 3);
        assert!(best_match(&els, Some("button"), "Надіслати").is_none());
        assert_eq!(els[1].center(), (60.0, 35.0));
    }
}
