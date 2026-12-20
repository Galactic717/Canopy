# Canopy

An open-source, local-first computer-use agent you talk to by voice or text.
It sees the screen, clicks and types for you, and asks before anything that
sends, deletes, pays or publishes. Models run on your own machine by default.

> **Status:** stage 0, a project skeleton. Nothing controls the computer yet.
> See [docs/roadmap.md](docs/roadmap.md).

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
pnpm, and a stable Rust toolchain. On Linux, Tauri also needs the WebKitGTK
development packages listed in `.github/workflows/ci.yml`.

```sh
# Core
cd core && uv sync && uv run pytest

# Desktop app
cd apps/desktop && pnpm install && pnpm tauri dev
```

## License

Apache-2.0, see [LICENSE](LICENSE). Model weights are downloaded separately
and keep their own licenses, listed in `models/manifest.json`.
