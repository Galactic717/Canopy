//! Serde types mirroring protocol/schema/action.schema.json and event.schema.json.

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ActionKind {
    Click,
    DoubleClick,
    Type,
    Key,
    Scroll,
    Drag,
    OpenApp,
    Wait,
    Zoom,
}

impl ActionKind {
    pub const ALL: [ActionKind; 9] = [
        ActionKind::Click,
        ActionKind::DoubleClick,
        ActionKind::Type,
        ActionKind::Key,
        ActionKind::Scroll,
        ActionKind::Drag,
        ActionKind::OpenApp,
        ActionKind::Wait,
        ActionKind::Zoom,
    ];
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Target {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub x: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub y: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub role: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub name: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub app: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Action {
    pub id: String,
    pub kind: ActionKind,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub target: Option<Target>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub to: Option<Target>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub text: Option<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub keys: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub dx: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub dy: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub app: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ms: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reason: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RiskLevel {
    Read,
    Reversible,
    Sensitive,
    Forbidden,
}

/// A rectangle in the coordinate space that actions use (logical points on macOS).
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Rect {
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: f64,
}

/// One line of the protocol, in either direction (protocol/schema/event.schema.json).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
pub enum Event {
    Ready {
        version: String,
        profile: String,
    },
    UserMessage {
        text: String,
    },
    FrameRequest {
        id: String,
    },
    Frame {
        id: String,
        png_base64: String,
        width: u32,
        height: u32,
        screen: Rect,
        /// Coarse hash of the picture; equal hashes mean the screen did not change.
        hash: String,
        /// Title of the foreground window.
        #[serde(default)]
        window: String,
        /// Usable elements of the foreground window, in screen coordinates.
        #[serde(default)]
        elements: Vec<crate::a11y::Element>,
    },
    ActionRequest {
        action: Action,
        risk: RiskLevel,
    },
    ConfirmRequest {
        action: Action,
        summary: String,
        #[serde(default, skip_serializing_if = "String::is_empty")]
        why: String,
        #[serde(default, skip_serializing_if = "String::is_empty")]
        window: String,
    },
    ConfirmResponse {
        action_id: String,
        approved: bool,
    },
    ActionResult {
        action_id: String,
        ok: bool,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        error: Option<String>,
    },
    Stop {
        reason: String,
    },
    AgentSay {
        text: String,
    },
    Error {
        message: String,
    },
    Listen {
        active: bool,
    },
    Transcript {
        text: String,
    },
    Voice {
        state: String,
        message: String,
    },
    Metrics {
        step: u32,
        action_id: String,
        #[serde(default)]
        look_ms: Option<u64>,
        #[serde(default)]
        think_ms: Option<u64>,
        #[serde(default)]
        act_ms: Option<u64>,
        #[serde(default)]
        total_ms: Option<u64>,
    },
    ModelsRequest {},
    /// What the model window shows; the shell passes it to the UI unread.
    Models {
        profile: String,
        hardware: serde_json::Value,
        server: serde_json::Value,
        roles: serde_json::Value,
        speech: serde_json::Value,
    },
    ModelDownload {
        id: String,
    },
    ModelProgress {
        id: String,
        state: String,
        done: u64,
        total: u64,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        message: Option<String>,
    },
    SettingsUpdate {
        settings: serde_json::Map<String, serde_json::Value>,
    },
}

impl Event {
    pub const TYPES: [&'static str; 20] = [
        "ready",
        "user_message",
        "frame_request",
        "frame",
        "action_request",
        "confirm_request",
        "confirm_response",
        "action_result",
        "stop",
        "agent_say",
        "error",
        "listen",
        "transcript",
        "voice",
        "metrics",
        "models_request",
        "models",
        "model_download",
        "model_progress",
        "settings_update",
    ];
}

#[cfg(test)]
mod tests {
    use super::*;

    const SCHEMA: &str = include_str!("../../../../protocol/schema/action.schema.json");
    const EVENTS: &str = include_str!("../../../../protocol/schema/event.schema.json");

    #[test]
    fn event_types_match_schema() {
        let schema: serde_json::Value = serde_json::from_str(EVENTS).unwrap();
        let mut from_schema: Vec<&str> = schema["oneOf"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v["title"].as_str().unwrap())
            .collect();
        let mut ours = Event::TYPES.to_vec();
        from_schema.sort();
        ours.sort();
        assert_eq!(from_schema, ours);
    }

    #[test]
    fn event_round_trip() {
        let line = r#"{"type":"action_result","action_id":"a1","ok":false,"error":"no driver"}"#;
        let event: Event = serde_json::from_str(line).unwrap();
        assert_eq!(serde_json::to_string(&event).unwrap(), line);
    }

    #[test]
    fn model_events_round_trip() {
        for line in [
            r#"{"type":"models_request"}"#,
            r#"{"type":"model_download","id":"parakeet-tdt-0.6b-v3-int8"}"#,
            r#"{"type":"model_progress","id":"x","state":"downloading","done":5,"total":10}"#,
            r#"{"type":"settings_update","settings":{"hands_model":"holo-3.1-4b"}}"#,
        ] {
            let event: Event = serde_json::from_str(line).unwrap();
            assert_eq!(serde_json::to_string(&event).unwrap(), line);
        }
    }

    #[test]
    fn kinds_match_schema() {
        let schema: serde_json::Value = serde_json::from_str(SCHEMA).unwrap();
        let mut from_schema: Vec<String> = schema["properties"]["kind"]["enum"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_str().unwrap().to_owned())
            .collect();
        let mut ours: Vec<String> = ActionKind::ALL
            .iter()
            .map(|k| {
                serde_json::to_value(k)
                    .unwrap()
                    .as_str()
                    .unwrap()
                    .to_owned()
            })
            .collect();
        from_schema.sort();
        ours.sort();
        assert_eq!(from_schema, ours);
    }

    #[test]
    fn rejects_unknown_fields() {
        let bad = r#"{"id":"a","kind":"wait","ms":10,"shell":"rm -rf /"}"#;
        assert!(serde_json::from_str::<Action>(bad).is_err());
    }
}
