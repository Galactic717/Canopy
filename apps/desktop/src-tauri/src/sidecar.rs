//! Starts and talks to the Python core (canopy_core.server) over a local socket.
//! Stage 1 implements this; stage 0 answers from the shell so the UI can be tried.

pub const CORE_MODULE: &str = "canopy_core.server";
