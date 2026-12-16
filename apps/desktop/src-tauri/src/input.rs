//! Mouse and keyboard. Stage 1 adds an enigo-based driver for macOS first.

use crate::protocol::Action;

pub trait InputDriver {
    fn perform(&mut self, action: &Action) -> Result<(), String>;
}

/// Placeholder until the real driver lands; refuses every action.
pub struct NoInput;

impl InputDriver for NoInput {
    fn perform(&mut self, _action: &Action) -> Result<(), String> {
        Err("input driver is not implemented yet (stage 1)".into())
    }
}
