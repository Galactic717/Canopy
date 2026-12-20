//! Screen capture of the main display with xcap (ScreenCaptureKit on macOS 14+).
//! Frames stay in memory and go only to the local core; they are never written to disk.

use base64::Engine;
use image::{imageops::FilterType, ImageFormat, RgbaImage};

use crate::protocol::Rect;

/// Frames are downscaled to this width: GUI models are trained on screenshots
/// of about this size, and smaller images are faster to encode and to read.
pub const MAX_WIDTH: u32 = 1280;

pub struct Frame {
    pub hash: String,
    pub png: Vec<u8>,
    pub width: u32,
    pub height: u32,
    pub screen: Rect,
}

impl Frame {
    pub fn png_base64(&self) -> String {
        base64::engine::general_purpose::STANDARD.encode(&self.png)
    }
}

pub trait Capturer {
    fn capture(&mut self) -> Result<Frame, String>;
}

/// Downscale (never upscale) and encode as PNG.
pub fn encode(image: RgbaImage, screen: Rect, max_width: u32) -> Result<Frame, String> {
    let image = if image.width() > max_width {
        let height =
            (image.height() as u64 * max_width as u64 / image.width() as u64).max(1) as u32;
        image::imageops::resize(&image, max_width, height, FilterType::Triangle)
    } else {
        image
    };
    let hash = coarse_hash(&image);
    let mut png = Vec::new();
    image
        .write_to(&mut std::io::Cursor::new(&mut png), ImageFormat::Png)
        .map_err(|e| e.to_string())?;
    Ok(Frame {
        hash,
        width: image.width(),
        height: image.height(),
        png,
        screen,
    })
}

/// A hash that ignores small changes such as a blinking cursor: the picture
/// is shrunk to 64x40 grey levels in steps of 16 before hashing.
pub fn coarse_hash(image: &RgbaImage) -> String {
    use std::hash::{Hash, Hasher};
    let small = image::imageops::resize(image, 64, 40, FilterType::Triangle);
    let mut hasher = std::collections::hash_map::DefaultHasher::new();
    for p in small.pixels() {
        let [r, g, b, _] = p.0;
        let grey = (r as u16 * 3 + g as u16 * 6 + b as u16) / 10;
        ((grey >> 4) as u8).hash(&mut hasher);
    }
    format!("{:016x}", hasher.finish())
}

pub struct MainDisplay;

impl Capturer for MainDisplay {
    fn capture(&mut self) -> Result<Frame, String> {
        let monitors = xcap::Monitor::all().map_err(|e| e.to_string())?;
        let monitor = monitors
            .iter()
            .find(|m| m.is_primary().unwrap_or(false))
            .or(monitors.first())
            .ok_or("no display found")?;
        let screen = Rect {
            x: monitor.x().map_err(|e| e.to_string())? as f64,
            y: monitor.y().map_err(|e| e.to_string())? as f64,
            width: monitor.width().map_err(|e| e.to_string())? as f64,
            height: monitor.height().map_err(|e| e.to_string())? as f64,
        };
        let image = monitor.capture_image().map_err(|e| e.to_string())?;
        // xcap's image crate may be a different version from ours; go through raw pixels.
        let (w, h) = (image.width(), image.height());
        let image = RgbaImage::from_raw(w, h, image.into_raw()).ok_or("bad frame buffer")?;
        encode(image, screen, MAX_WIDTH)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn downscales_keeping_aspect() {
        let screen = Rect {
            x: 0.0,
            y: 0.0,
            width: 1440.0,
            height: 900.0,
        };
        let frame = encode(RgbaImage::new(2880, 1800), screen, 1280).unwrap();
        assert_eq!((frame.width, frame.height), (1280, 800));
        assert_eq!(&frame.png[1..4], b"PNG");
        let small = encode(RgbaImage::new(640, 400), screen, 1280).unwrap();
        assert_eq!((small.width, small.height), (640, 400));
    }

    #[test]
    fn hash_ignores_tiny_changes_but_not_big_ones() {
        let base = RgbaImage::from_pixel(640, 400, image::Rgba([200, 200, 200, 255]));
        let mut cursor = base.clone();
        cursor.put_pixel(10, 10, image::Rgba([0, 0, 0, 255]));
        let mut dialog = base.clone();
        for x in 100..500 {
            for y in 100..300 {
                dialog.put_pixel(x, y, image::Rgba([20, 20, 20, 255]));
            }
        }
        assert_eq!(coarse_hash(&base), coarse_hash(&cursor));
        assert_ne!(coarse_hash(&base), coarse_hash(&dialog));
    }
}
