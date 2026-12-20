# Architecture

Canopy has three parts: a **client** (Tauri, Rust + React), an **agent core**
(Python) and **local models**. Every action passes the core's policy engine and
judge, and then the client's executor checks it again before it touches the
mouse or keyboard.

```
┌──────── Client · Tauri (Rust) ───────┐   ┌──────── Core · Python ────────┐   ┌──── Models · local ────┐
│ UI: panel, timeline, confirm cards   │◄─►│ Voice pipeline (Pipecat)      │◄─►│ Parakeet → LLM → Piper │
│ Capture: frames + a11y tree          │──►│ Orchestrator: talker + hands  │◄─►│ Holo / GUI-Owl         │
│ Executor: input, overlay, stop       │◄──│ Policy engine + judge         │◄─►│ Judge model            │
└──────────────────────────────────────┘   └───────────────────────────────┘   └────────────────────────┘
```

## How the client and the core talk

The client starts the core as a child process and they exchange one JSON event
per line on the core's stdin and stdout (`protocol/schema/event.schema.json`).
The core logs to stderr only. No local port is opened, so another program on
the machine cannot send the core a task or answer a confirmation. The client
also ignores any `confirm_response` that comes from the core: only its own UI
can confirm. The core opens the microphone and speakers itself (Pipecat's
local audio transport), so no audio passes through the protocol.

## Voice and text loop

1. Microphone audio goes through Silero VAD and a smart-turn model that detect
   the end of an utterance. Chat text enters the same path as a
   `user_message` event.
2. Parakeet TDT 0.6B v3 (int8, through sherpa-onnx on the CPU) transcribes each
   speech segment, Ukrainian or English.
3. The orchestrator runs two channels in parallel. **Talker**: a general model
   that reads every message, spoken or typed, and decides in one call whether
   it is a new task, a correction, a question, small talk, stop or resume; it
   answers questions and small talk itself, while the hands keep working.
   **Hands**: a GUI model that plans and performs actions. The talker never
   rewrites the user's words into a goal and cannot confirm anything; when no
   talker model answers, fixed rules route the message instead.
4. Piper voices (through sherpa-onnx, not Piper's GPL-3.0 runtime) speak short
   replies: each step, confirmation requests and the result. When the user
   starts talking, speech stops and the agent pauses after the action in
   flight. "Стоп" ends the task, "продовжуй" resumes it, and anything else is
   added to the goal as a correction.
5. Push to talk (Ctrl+Alt+Space or the Говорити button) is the default. The
   always-on mode mutes the microphone while Canopy speaks, because there is no
   echo cancellation yet. A spoken "так" cannot confirm a sensitive action;
   confirmation stays a click in the window.
6. MVP latency targets on the standard profile: first voice reaction under
   1.5 s, one action step under 3 s.

## Computer control

- **Perception:** the core asks for a frame when it needs one. Each frame is a
  1280 px wide PNG of the main display, a coarse hash that ignores small changes
  such as a blinking cursor, and up to 80 usable elements of the foreground
  window from UI Automation on Windows (role, name, bounds, focus, password
  flag). After an action that should change the screen, the core looks again
  every 250 ms (up to four times) until the hash changes, instead of asking the
  model about a screen that has not caught up.
- **Actions:** a typed schema (`protocol/schema/action.schema.json`):
  `click`, `double_click`, `type`, `key`, `scroll`, `drag`, `open_app`, `wait`,
  `zoom`. Coordinates are in the screen space the frame reports.
- **Targeting:** the model names an element by its number in the list when it
  can; the core turns that into the element's centre and keeps its real name, so
  the safety rules check "Надіслати" rather than a pixel. Pixel coordinates are
  the fallback. A `{role, name}` target is looked up in the live tree by the shell.
- **Reflexes:** when the next steps are certain (focus the address bar, type,
  press Enter), the model may send up to three actions at once; they run one
  after another without a new look or model call. A failed one drops the rest.
- **Executor (Rust):** checks its deny-list and the confirmation, refuses to
  type when the focused field is a password box, performs the action and
  returns the result.
- **Metrics:** every step reports how long the look, the model and the action
  took; the panel shows the last step.

## Models and hardware profiles

The model router assigns three roles: talker, hands and judge. Which models fill
them depends on the hardware profile detected on first run.

| Profile | Hardware | Models |
|---|---|---|
| `small` | 8–16 GB RAM, CPU or weak GPU | Holo-3.1-4B, Qwen3.5 2B–4B |
| `standard` | 16–32 GB RAM and a GPU with 12 GB+ (or Apple Silicon with 16 GB+) | Holo-3.1-9B or GUI-Owl-1.5-8B, mid-size Qwen3.5 |
| `max` | GPU with 24 GB+ (or Apple Silicon with 32 GB+) | Holo4-35B-A3B (Holo-3.1-35B-A3B as alternative), Qwen3.8 27B |

The boundaries are a starting point and will be set by measurements in stage 0.

### Frame cost

Each step reads the screen and the foreground window's elements at the same
time. On Windows the elements come from one UI Automation search with the
needed properties cached, instead of several calls into the target app per
element. The screenshot is downscaled with SIMD and saved as PNG with fast
compression: about 20 ms for a 2560x1440 screen instead of about 120 ms.

### The model window

The UI asks the core with `models_request` and gets one `models` event: the
profile and hardware, whether the model server answers and which names it
lists (`GET /v1/models`), and for each role the chosen and the recommended
model. Chat models are the server's to get (`ollama pull`); Canopy only
checks that the chosen name is served.

Speech models are files Canopy downloads itself on `model_download`, with
`model_progress` events, and only entries of the manifest. A finished
download starts the voice loop if it was waiting for that model.

`settings_update` saves the server address and model names in
`settings.json` in the data folder and points the running hands, talker and
judge at them at once. The address must be on this computer unless
`CANOPY_ALLOW_REMOTE_LLM=1`, because screenshots go to it. Environment
variables win over saved settings.

### Installed builds

The installer ships the core's source and `uv.lock` as resources and `uv.exe`
next to the app. On start the shell runs
`uv run --frozen --no-dev --extra voice --python 3.12`, with the Python
environment, the Python itself and bytecode in the data folder, so the
install folder is never written to. The first start needs the internet once
to fetch Python and the locked packages; later starts are offline. See
[releasing](releasing.md).

## Safety

See [threat-model.md](threat-model.md). In short: risk is decided by fixed
rules in code and a judge model, never by the hands model alone; sensitive
actions wait for an explicit confirmation; forbidden actions stop the agent and
hand control back to the user; the Rust executor keeps its own deny list.
