//! The emergency stop: press Esc twice within `DOUBLE_PRESS` while the agent runs.
//!
//! Esc is registered as a global shortcut only while a session runs, so the
//! rest of the time it reaches other apps as usual. Esc presses that the
//! executor itself sends are ignored.

use std::time::{Duration, Instant};

pub const STOP_KEY: &str = "Escape";
pub const DOUBLE_PRESS: Duration = Duration::from_millis(600);
/// Presses this soon after the agent itself pressed Esc are its own.
pub const OWN_PRESS: Duration = Duration::from_millis(250);

#[derive(Default)]
pub struct DoubleEsc {
    last_press: Option<Instant>,
    last_own: Option<Instant>,
}

impl DoubleEsc {
    /// Call when the executor is about to press Esc.
    pub fn own_press(&mut self, now: Instant) {
        self.last_own = Some(now);
    }

    /// Returns true when this press completes a double press.
    pub fn press(&mut self, now: Instant) -> bool {
        if self
            .last_own
            .is_some_and(|t| now.duration_since(t) < OWN_PRESS)
        {
            return false;
        }
        let double = self
            .last_press
            .is_some_and(|t| now.duration_since(t) < DOUBLE_PRESS);
        self.last_press = if double { None } else { Some(now) };
        double
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn two_quick_presses_stop() {
        let t = Instant::now();
        let mut d = DoubleEsc::default();
        assert!(!d.press(t));
        assert!(d.press(t + Duration::from_millis(300)));
        assert!(!d.press(t + Duration::from_millis(400)));
    }

    #[test]
    fn slow_presses_do_not_stop() {
        let t = Instant::now();
        let mut d = DoubleEsc::default();
        assert!(!d.press(t));
        assert!(!d.press(t + Duration::from_millis(900)));
    }

    #[test]
    fn the_agents_own_esc_is_ignored() {
        let t = Instant::now();
        let mut d = DoubleEsc::default();
        assert!(!d.press(t));
        d.own_press(t + Duration::from_millis(100));
        assert!(!d.press(t + Duration::from_millis(150)));
    }
}
