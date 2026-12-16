//! Accessibility tree: AX API on macOS, UI Automation on Windows, AT-SPI on Linux.
//! Used to resolve {role, name} targets and to spot secure text fields.

#[derive(Debug, Clone)]
pub struct Element {
    pub role: String,
    pub name: String,
    pub app: String,
    pub bounds: (f64, f64, f64, f64),
}

pub trait A11yTree {
    fn find(&self, role: &str, name: &str) -> Result<Option<Element>, String>;
}
