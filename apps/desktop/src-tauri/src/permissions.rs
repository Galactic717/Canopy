//! OS permission checks. On macOS the agent needs Screen Recording and
//! Accessibility (to send input); the microphone comes with voice in stage 2.

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Granted,
    Denied,
    Unknown,
}

#[derive(Debug, Clone, Copy, serde::Serialize)]
pub struct Permissions {
    pub screen_recording: Status,
    pub accessibility: Status,
}

impl Permissions {
    pub fn ready(&self) -> bool {
        self.screen_recording != Status::Denied && self.accessibility != Status::Denied
    }
}

#[cfg(target_os = "macos")]
mod mac {
    #[link(name = "CoreGraphics", kind = "framework")]
    extern "C" {
        pub fn CGPreflightScreenCaptureAccess() -> bool;
        pub fn CGRequestScreenCaptureAccess() -> bool;
    }
    #[link(name = "ApplicationServices", kind = "framework")]
    extern "C" {
        pub fn AXIsProcessTrusted() -> bool;
    }
}

fn status(granted: bool) -> Status {
    if granted {
        Status::Granted
    } else {
        Status::Denied
    }
}

#[cfg(target_os = "macos")]
pub fn check() -> Permissions {
    // SAFETY: both calls take no arguments and only read the process's TCC state.
    unsafe {
        Permissions {
            screen_recording: status(mac::CGPreflightScreenCaptureAccess()),
            accessibility: status(mac::AXIsProcessTrusted()),
        }
    }
}

/// Windows needs no per-app grant for capture or input. Input cannot reach
/// windows that run as administrator (UIPI), which is intended.
#[cfg(target_os = "windows")]
pub fn check() -> Permissions {
    let _ = status;
    Permissions {
        screen_recording: Status::Granted,
        accessibility: Status::Granted,
    }
}

#[cfg(not(any(target_os = "macos", target_os = "windows")))]
pub fn check() -> Permissions {
    let _ = status;
    Permissions {
        screen_recording: Status::Unknown,
        accessibility: Status::Unknown,
    }
}

/// Show the system prompt for Screen Recording and open the Accessibility
/// pane, where the user adds Canopy themselves.
#[cfg(target_os = "macos")]
pub fn request() {
    // SAFETY: no arguments; shows the system prompt at most once per launch.
    unsafe {
        mac::CGRequestScreenCaptureAccess();
    }
    let _ = std::process::Command::new("/usr/bin/open")
        .arg("x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")
        .status();
}

#[cfg(not(target_os = "macos"))]
pub fn request() {}
