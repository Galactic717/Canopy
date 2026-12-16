// Stage 0: the capture, input and sidecar modules are declared but not wired yet.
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

use tauri::{Emitter, Manager, State};

use executor::Executor;
use input::NoInput;
use protocol::AgentEvent;

struct AppState {
    stop: Arc<AtomicBool>,
    executor: Mutex<Executor<NoInput>>,
}

fn emit(app: &tauri::AppHandle, event: AgentEvent) {
    let _ = app.emit("agent-event", event);
}

#[tauri::command]
fn user_message(app: tauri::AppHandle, state: State<AppState>, text: String) {
    state.stop.store(false, Ordering::SeqCst);
    let _ = text;
    emit(
        &app,
        AgentEvent::AgentSay {
            text: "Ядро ще не підключене: це каркас етапу 0.".into(),
        },
    );
}

#[tauri::command]
fn confirm_response(state: State<AppState>, action_id: String, approved: bool) {
    if approved {
        if let Ok(mut ex) = state.executor.lock() {
            ex.confirm(&action_id);
        }
    }
}

#[tauri::command]
fn stop(app: tauri::AppHandle, state: State<AppState>, reason: String) {
    state.stop.store(true, Ordering::SeqCst);
    emit(&app, AgentEvent::Stop { reason });
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            let stop = Arc::new(AtomicBool::new(false));
            app.manage(AppState {
                executor: Mutex::new(Executor::new(NoInput, stop.clone())),
                stop,
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            user_message,
            confirm_response,
            stop
        ])
        .run(tauri::generate_context!())
        .expect("error while running Canopy");
}
