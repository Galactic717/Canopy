// Stage 0: the capture, input and a11y modules are declared but not wired yet.
#![allow(dead_code)]

mod a11y;
mod capture;
mod executor;
mod hotkeys;
mod input;
mod overlay;
mod permissions;
mod protocol;
mod sidecar;

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

use tauri::{AppHandle, Emitter, Manager, RunEvent, State};

use executor::Executor;
use input::NoInput;
use protocol::Event;
use sidecar::Sidecar;

struct AppState {
    stop: Arc<AtomicBool>,
    executor: Mutex<Executor<NoInput>>,
    core: Mutex<Option<Sidecar>>,
}

fn to_ui(app: &AppHandle, event: Event) {
    let _ = app.emit("agent-event", event);
}

fn to_core(state: &AppState, event: &Event) -> Result<(), String> {
    let core = state.core.lock().map_err(|_| "core lock poisoned")?;
    match core.as_ref() {
        Some(core) => core.send(event).map_err(|e| e.to_string()),
        None => Err("the core is not running".into()),
    }
}

/// Every line from the core passes through here. Actions go to the executor,
/// which applies its own deny-list; the rest goes to the UI.
fn on_core_event(app: &AppHandle, event: Event) {
    let state = app.state::<AppState>();
    match event {
        Event::ActionRequest { action, .. } => {
            let result = state
                .executor
                .lock()
                .map_err(|_| "executor lock poisoned".to_string())
                .and_then(|mut ex| ex.execute(&action).map_err(|e| format!("{e:?}")));
            let reply = Event::ActionResult {
                action_id: action.id.clone(),
                ok: result.is_ok(),
                error: result.err(),
            };
            let _ = to_core(&state, &reply);
            to_ui(app, reply);
        }
        // Only the shell's own UI can confirm; a confirmation from the core is ignored.
        Event::ConfirmResponse { .. } | Event::UserMessage { .. } => {}
        other => to_ui(app, other),
    }
}

#[tauri::command]
fn user_message(state: State<AppState>, text: String) -> Result<(), String> {
    state.stop.store(false, Ordering::SeqCst);
    to_core(&state, &Event::UserMessage { text })
}

#[tauri::command]
fn confirm_response(
    state: State<AppState>,
    action_id: String,
    approved: bool,
) -> Result<(), String> {
    if approved {
        if let Ok(mut ex) = state.executor.lock() {
            ex.confirm(&action_id);
        }
    }
    to_core(
        &state,
        &Event::ConfirmResponse {
            action_id,
            approved,
        },
    )
}

#[tauri::command]
fn stop(app: AppHandle, state: State<AppState>, reason: String) {
    // The shell stops first, so a stuck core cannot keep the agent running.
    state.stop.store(true, Ordering::SeqCst);
    let event = Event::Stop { reason };
    let _ = to_core(&state, &event);
    to_ui(&app, event);
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .setup(|app| {
            let stop = Arc::new(AtomicBool::new(false));
            app.manage(AppState {
                executor: Mutex::new(Executor::new(NoInput, stop.clone())),
                stop,
                core: Mutex::new(None),
            });
            let handle = app.handle().clone();
            let core = Sidecar::spawn(move |event| on_core_event(&handle, event));
            match core {
                Ok(core) => *app.state::<AppState>().core.lock().unwrap() = Some(core),
                Err(e) => to_ui(
                    app.handle(),
                    Event::Error {
                        message: format!("could not start the core: {e}"),
                    },
                ),
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            user_message,
            confirm_response,
            stop
        ])
        .build(tauri::generate_context!())
        .expect("error while building Canopy");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(core) = handle.state::<AppState>().core.lock().unwrap().take() {
                core.kill();
            }
        }
    });
}
