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
use std::time::Instant;

use tauri::{AppHandle, Emitter, Manager, RunEvent, State};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

use capture::{Capturer, MainDisplay};
use executor::{Confirmations, Executor};
use hotkeys::DoubleEsc;
use input::EnigoDriver;
use protocol::{ActionKind, Event};
use sidecar::Sidecar;

struct AppState {
    stop: Arc<AtomicBool>,
    executor: Mutex<Executor<EnigoDriver>>,
    confirmations: Confirmations,
    esc: Mutex<DoubleEsc>,
    core: Mutex<Option<Sidecar>>,
}

fn to_ui(app: &AppHandle, event: Event) {
    let _ = app.emit("agent-event", event);
}

fn to_core(state: &AppState, event: &Event) -> Result<(), String> {
    let core = state.core.lock().map_err(|_| "core lock poisoned")?;
    match core.as_ref() {
        Some(core) => core.send(event).map_err(|e| e.to_string()),
        None => Err("ядро не запущене".into()),
    }
}

/// Esc becomes a global shortcut only while a session runs.
fn begin_session(app: &AppHandle) {
    overlay::show(app);
    let shortcuts = app.global_shortcut();
    if !shortcuts.is_registered(hotkeys::STOP_KEY) {
        if let Err(e) = shortcuts.register(hotkeys::STOP_KEY) {
            to_ui(
                app,
                Event::Error {
                    message: format!("не вдалося зареєструвати Esc для зупинки: {e}"),
                },
            );
        }
    }
}

fn end_session(app: &AppHandle) {
    overlay::hide(app);
    let _ = app.global_shortcut().unregister(hotkeys::STOP_KEY);
    app.state::<AppState>().confirmations.clear();
}

fn stop_now(app: &AppHandle, reason: &str) {
    let state = app.state::<AppState>();
    // The shell stops first, so a stuck core cannot keep the agent running.
    state.stop.store(true, Ordering::SeqCst);
    end_session(app);
    let event = Event::Stop {
        reason: reason.into(),
    };
    let _ = to_core(&state, &event);
    to_ui(app, event);
}

/// Every line from the core passes through here.
fn on_core_event(app: &AppHandle, event: Event) {
    let state = app.state::<AppState>();
    match event {
        Event::FrameRequest { id } => {
            // A task is running (it may have started by voice): arm the Esc stop.
            begin_session(app);
            // The accessibility tree and the screenshot are independent, so
            // read both at once; the step waits only for the slower one.
            let (snapshot, captured) = std::thread::scope(|s| {
                let tree = s.spawn(a11y::snapshot);
                let captured = MainDisplay.capture();
                (tree.join().unwrap_or_default(), captured)
            });
            let reply = match captured {
                Ok(frame) => Event::Frame {
                    png_base64: frame.png_base64(),
                    width: frame.width,
                    height: frame.height,
                    screen: frame.screen,
                    hash: frame.hash,
                    window: snapshot.window,
                    elements: snapshot.elements,
                    id,
                },
                Err(e) => Event::Error {
                    message: format!("frame {id}: {e}"),
                },
            };
            let _ = to_core(&state, &reply);
        }
        Event::ActionRequest { action, risk } => {
            to_ui(
                app,
                Event::ActionRequest {
                    action: action.clone(),
                    risk,
                },
            );
            if action.kind == ActionKind::Key
                && action
                    .keys
                    .iter()
                    .any(|k| executor::normalize_key(k) == "esc")
            {
                if let Ok(mut esc) = state.esc.lock() {
                    esc.own_press(Instant::now());
                }
            }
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
        Event::Stop { reason } => {
            // The core ended the task: nothing it sent earlier may still run.
            state.stop.store(true, Ordering::SeqCst);
            end_session(app);
            to_ui(app, Event::Stop { reason });
        }
        // Only the shell's own UI can confirm or start a task; the same events
        // from the core are ignored.
        Event::ConfirmResponse { .. }
        | Event::UserMessage { .. }
        | Event::Frame { .. }
        | Event::Listen { .. }
        | Event::ModelsRequest {}
        | Event::ModelDownload { .. }
        | Event::SettingsUpdate { .. } => {}
        other => to_ui(app, other),
    }
}

#[tauri::command]
fn permissions() -> permissions::Permissions {
    permissions::check()
}

#[tauri::command]
fn request_permissions() {
    permissions::request();
}

#[tauri::command]
fn user_message(app: AppHandle, state: State<AppState>, text: String) -> Result<(), String> {
    if !permissions::check().ready() {
        return Err("Canopy потрібні дозволи «Запис екрана» та «Універсальний доступ».".into());
    }
    state.stop.store(false, Ordering::SeqCst);
    begin_session(&app);
    to_core(&state, &Event::UserMessage { text })
}

#[tauri::command]
fn confirm_response(
    state: State<AppState>,
    action_id: String,
    approved: bool,
) -> Result<(), String> {
    if approved {
        state.confirmations.confirm(&action_id);
    }
    to_core(
        &state,
        &Event::ConfirmResponse {
            action_id,
            approved,
        },
    )
}

/// Push to talk, from the hotkey or the UI button. Pressing clears an earlier
/// stop, since the next utterance may be a new task.
fn set_listening(app: &AppHandle, active: bool) {
    let state = app.state::<AppState>();
    if active {
        state.stop.store(false, Ordering::SeqCst);
    }
    let _ = to_core(&state, &Event::Listen { active });
}

#[tauri::command]
fn listen(app: AppHandle, active: bool) {
    set_listening(&app, active);
}

#[tauri::command]
fn stop(app: AppHandle, reason: String) {
    stop_now(&app, &reason);
}

#[tauri::command]
fn models_request(state: State<AppState>) -> Result<(), String> {
    to_core(&state, &Event::ModelsRequest {})
}

#[tauri::command]
fn model_download(state: State<AppState>, id: String) -> Result<(), String> {
    to_core(&state, &Event::ModelDownload { id })
}

#[tauri::command]
fn settings_update(
    state: State<AppState>,
    settings: serde_json::Map<String, serde_json::Value>,
) -> Result<(), String> {
    to_core(&state, &Event::SettingsUpdate { settings })
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let shortcuts = tauri_plugin_global_shortcut::Builder::new()
        .with_handler(|app, shortcut, event| {
            let ptt = hotkeys::PUSH_TO_TALK
                .parse::<tauri_plugin_global_shortcut::Shortcut>()
                .map(|s| &s == shortcut)
                .unwrap_or(false);
            if ptt {
                set_listening(app, event.state() == ShortcutState::Pressed);
                return;
            }
            if event.state() != ShortcutState::Pressed {
                return;
            }
            let double = app
                .state::<AppState>()
                .esc
                .lock()
                .map(|mut esc| esc.press(Instant::now()))
                .unwrap_or(false);
            if double {
                stop_now(app, "user_hotkey");
            }
        })
        .build();

    let app = tauri::Builder::default()
        .plugin(shortcuts)
        .setup(|app| {
            let stop = Arc::new(AtomicBool::new(false));
            let confirmations = Confirmations::default();
            app.manage(AppState {
                executor: Mutex::new(Executor::new(
                    EnigoDriver,
                    stop.clone(),
                    confirmations.clone(),
                )),
                confirmations,
                stop,
                esc: Mutex::new(DoubleEsc::default()),
                core: Mutex::new(None),
            });
            if let Err(e) = app.global_shortcut().register(hotkeys::PUSH_TO_TALK) {
                to_ui(
                    app.handle(),
                    Event::Error {
                        message: format!("не вдалося зареєструвати Ctrl+Alt+Space: {e}"),
                    },
                );
            }
            let handle = app.handle().clone();
            let resources = app.path().resource_dir().ok();
            match Sidecar::spawn(resources.as_deref(), move |event| {
                on_core_event(&handle, event)
            }) {
                Ok(core) => *app.state::<AppState>().core.lock().unwrap() = Some(core),
                Err(e) => to_ui(
                    app.handle(),
                    Event::Error {
                        message: format!("не вдалося запустити ядро: {e}"),
                    },
                ),
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            permissions,
            request_permissions,
            user_message,
            confirm_response,
            listen,
            stop,
            models_request,
            model_download,
            settings_update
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
