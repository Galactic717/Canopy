//! Screen capture. Stage 1: ScreenCaptureKit on macOS, xcap elsewhere.
//! Frames stay in memory and go only to the local core; they are never written to disk.

pub struct Frame {
    pub width: u32,
    pub height: u32,
    /// RGBA pixels.
    pub pixels: Vec<u8>,
}

pub trait Capturer {
    fn capture(&mut self) -> Result<Frame, String>;
}
