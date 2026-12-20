# Canopy

An open-source, local-first computer-use agent you talk to by voice or text.
It sees the screen, clicks and types for you, and asks before anything that
sends, deletes, pays or publishes. Models run on your own machine by default.

> **Status:** alpha. Stages 0 to 5 are in code and CI; Windows 10/11 is the
> main platform. Not yet tested on a real PC.
> See [docs/roadmap.md](docs/roadmap.md) and, to try it,
> [docs/install-windows.md](docs/install-windows.md).

## How it fits together

- **Desktop shell** (`apps/desktop`): Tauri 2 with a React UI. Owns screen
  capture, mouse and keyboard, the accessibility tree, the overlay and the
  action executor, which keeps its own deny-list.
- **Core** (`core`): Python. The voice loop (Pipecat), the agent loop, the
  policy engine that assigns a risk level to each action, model routing and
  the audit log.
- **Models** (`models/manifest.json`): open-weight models served locally
  through Ollama, llama.cpp, MLX-LM or vLLM. A GUI model for the hands, a
  general model for conversation, a small judge model, speech-to-text and
  text-to-speech. Which ones load depends on the hardware profile.
- **Protocol** (`protocol/schema`): JSON Schema for actions and events shared
  by the shell and the core.

Details: [architecture](docs/architecture.md),
[stack decision](docs/adr/0001-stack.md),
[threat model](docs/threat-model.md).

## Repository layout

```
apps/desktop/        Tauri 2 shell and React UI
  src/               UI
  src-tauri/         Rust: capture, input, a11y, executor, overlay, hotkeys
core/                Python core (canopy_core)
protocol/schema/     action and event schemas
models/              model manifest (weights are downloaded, never committed)
docs/                ADRs, architecture, threat model, roadmap
evals/               task and safety suites
sandbox/             disposable desktop for testing
```

## Development

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22 with
pnpm, and a stable Rust toolchain. On Windows, Rust needs the Visual Studio
Build Tools with the C++ workload; WebView2 ships with Windows 10/11. On
Linux, Tauri needs the development packages listed in `.github/workflows/ci.yml`.

```sh
# Core
cd core && uv sync && uv run pytest

# Desktop app
cd apps/desktop && pnpm install && pnpm tauri dev
```

The agent talks to a local OpenAI-compatible server. The app's **Моделі**
window picks the server and the models and saves them in `settings.json` in
the data folder. Environment variables, all optional, win over saved settings:

| Variable | Default | Meaning |
|---|---|---|
| `CANOPY_LLM_URL` | `http://localhost:11434/v1` | Local model server (Ollama shown) |
| `CANOPY_HANDS_MODEL` | the profile's pick, e.g. `hf.co/prithivMLmods/Holo-3.1-9B-GGUF` | Model name as the server knows it (`ollama pull` that name) |
| `CANOPY_HANDS_COORDS` | the model's format from the manifest, `norm1000` for Holo | How the model reports points: `pixel`, `norm1` or `norm1000` |
| `CANOPY_TALKER_MODEL` | the profile's pick, e.g. `qwen3.5:9b` | General model that routes messages and answers questions |
| `CANOPY_TALKER` | `on` | `off` routes messages by fixed rules only |
| `CANOPY_JUDGE_MODEL` | the profile's pick, e.g. `qwen3.5:2b` | Small model that may raise an action's risk level |
| `CANOPY_JUDGE` | `on` | `off` leaves risk to the fixed rules |
| `CANOPY_ALLOWED_APPS` | empty | Comma-separated window names the agent may act in, e.g. `edge,explorer` |
| `CANOPY_DATA_DIR` | `%APPDATA%\Canopy` | Settings, speech models and the audit log |
| `CANOPY_ALLOW_REMOTE_LLM` | unset | `1` allows a model server on another computer; screenshots go to it |

Voice (optional): install the extra and download the speech models once
(about 0.8 GB) in the **Моделі** window or from the command line, then hold
Ctrl+Alt+Space and speak.

```sh
cd core && uv sync --extra voice
uv run python -m canopy_core.models download
```

`CANOPY_VOICE` picks the mode: `ptt` (default, push to talk), `always` or `off`.
In `always` mode speech can stop, pause or ask at any time, but a new task or a
change to the running one needs Ctrl+Alt+Space held, because the microphone
also hears speakers.
Speech models are pinned to a Hub commit in `models/manifest.json`, and every
file is checked against the hash the Hub lists. `CANOPY_DEV=1` allows entries
without a pinned revision while you try a new model.

While the agent runs, pressing Esc twice stops it. On Windows the agent
cannot control windows that run as administrator, because Windows blocks input
from normal apps to elevated ones; that is intended. (On macOS the app asks for
Screen Recording and Accessibility first.)

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md). Please report security problems
privately, as [SECURITY.md](SECURITY.md) explains. Releases:
[docs/releasing.md](docs/releasing.md).

## License

Apache-2.0, see [LICENSE](LICENSE). Model weights are downloaded separately
and keep their own licenses, listed in `models/manifest.json`.
