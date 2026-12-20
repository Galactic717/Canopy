//! Screen capture of the main display with xcap (ScreenCaptureKit on macOS 14+).
//! Frames stay in memory and go only to the local core; they are never written to disk.

use base64::Engine;
use image::{imageops::FilterType, RgbaImage};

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

/// Bilinear downscale with SIMD; about 20 times faster than image's resize
/// for a 2560x1440 screen. Screenshots are opaque, so alpha is left alone.
pub fn downscale(image: RgbaImage, width: u32, height: u32) -> Result<RgbaImage, String> {
    use fast_image_resize::{
        images::Image, FilterType as F, PixelType, ResizeAlg, ResizeOptions, Resizer,
    };
    let (w, h) = (image.width(), image.height());
    let src =
        Image::from_vec_u8(w, h, image.into_raw(), PixelType::U8x4).map_err(|e| e.to_string())?;
    let mut dst = Image::new(width, height, PixelType::U8x4);
    let options = ResizeOptions::new()
        .resize_alg(ResizeAlg::Convolution(F::Bilinear))
        .use_alpha(false);
    Resizer::new()
        .resize(&src, &mut dst, &options)
        .map_err(|e| e.to_string())?;
    RgbaImage::from_raw(width, height, dst.into_vec()).ok_or_else(|| "bad resize buffer".into())
}

/// Downscale (never upscale) and encode as PNG with fast compression: the
/// frame goes through a pipe to a local model, so a smaller file saves
/// almost nothing while strong compression costs about 120 ms.
pub fn encode(image: RgbaImage, screen: Rect, max_width: u32) -> Result<Frame, String> {
    use image::codecs::png::{CompressionType, FilterType as PngFilter, PngEncoder};
    use image::ImageEncoder;
    let image = if image.width() > max_width {
        let height =
            (image.height() as u64 * max_width as u64 / image.width() as u64).max(1) as u32;
        downscale(image, max_width, height)?
    } else {
        image
    };
    let hash = coarse_hash(&image);
    let mut png = Vec::new();
    PngEncoder::new_with_quality(&mut png, CompressionType::Fast, PngFilter::Adaptive)
        .write_image(
            image.as_raw(),
            image.width(),
            image.height(),
            image::ExtendedColorType::Rgba8,
        )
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

#[cfg(test)]
mod bench {
    use super::*;
    use image::codecs::png::{CompressionType, FilterType as PngFilter, PngEncoder};
    use image::ImageEncoder;

    /// A screen-like picture: flat panels, lines of "text" and a photo area.
    fn screen_like(w: u32, h: u32) -> RgbaImage {
        let mut seed = 7u32;
        let mut rnd = || {
            seed ^= seed << 13;
            seed ^= seed >> 17;
            seed ^= seed << 5;
            seed
        };
        RgbaImage::from_fn(w, h, |x, y| {
            if y < 80 {
                image::Rgba([235, 235, 240, 255])
            } else if x > w * 2 / 3 && y > h / 2 {
                let v = (rnd() & 0xff) as u8;
                image::Rgba([v, v / 2, 255 - v, 255])
            } else if (y / 18) % 2 == 0 && (x / 7 + y) % 11 < 7 && rnd() % 3 == 0 {
                image::Rgba([30, 30, 30, 255])
            } else {
                image::Rgba([255, 255, 255, 255])
            }
        })
    }

    #[test]
    #[ignore = "prints timings; run with --release -- --ignored --nocapture"]
    fn encode_timings() {
        let big = screen_like(2560, 1440);
        let screen = Rect {
            x: 0.0,
            y: 0.0,
            width: 2560.0,
            height: 1440.0,
        };
        let t = std::time::Instant::now();
        let frame = encode(big.clone(), screen, MAX_WIDTH).unwrap();
        eprintln!(
            "encode now: {:?}, {} KB",
            t.elapsed(),
            frame.png.len() / 1024
        );

        let t = std::time::Instant::now();
        let _ = image::imageops::resize(&big, 1280, 720, FilterType::Triangle);
        eprintln!("resize triangle (before): {:?}", t.elapsed());
        let t = std::time::Instant::now();
        let small = downscale(big.clone(), 1280, 720).unwrap();
        eprintln!("resize simd bilinear (now): {:?}", t.elapsed());
        let t = std::time::Instant::now();
        let _ = coarse_hash(&small);
        eprintln!("hash: {:?}", t.elapsed());
        for (name, c, f) in [
            ("default", CompressionType::Default, PngFilter::Adaptive),
            ("fast", CompressionType::Fast, PngFilter::Adaptive),
            ("fast/sub", CompressionType::Fast, PngFilter::Sub),
        ] {
            let t = std::time::Instant::now();
            let mut out = Vec::new();
            PngEncoder::new_with_quality(&mut out, c, f)
                .write_image(small.as_raw(), 1280, 720, image::ExtendedColorType::Rgba8)
                .unwrap();
            eprintln!("png {name}: {:?}, {} KB", t.elapsed(), out.len() / 1024);
        }
        let rgb = image::DynamicImage::ImageRgba8(small.clone()).to_rgb8();
        let t = std::time::Instant::now();
        let mut out = Vec::new();
        PngEncoder::new_with_quality(&mut out, CompressionType::Fast, PngFilter::Adaptive)
            .write_image(rgb.as_raw(), 1280, 720, image::ExtendedColorType::Rgb8)
            .unwrap();
        eprintln!("png fast rgb: {:?}, {} KB", t.elapsed(), out.len() / 1024);
    }
}
