//! OS permission checks (Screen Recording, Accessibility, Microphone on macOS).
//! The UI shows a setup screen until every permission is granted.

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Permission {
    ScreenRecording,
    Accessibility,
    Microphone,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Granted,
    Denied,
    Unknown,
}

/// Stage 0 cannot query the OS yet, so every permission reads as unknown.
pub fn status(_p: Permission) -> Status {
    Status::Unknown
}
