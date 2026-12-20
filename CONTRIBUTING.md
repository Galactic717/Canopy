# Contributing to Canopy

Thanks for helping. Canopy controls a real computer, so the bar for safety is
higher than for most desktop apps; the rules below exist for that reason.

## Set up

Windows 10/11 is the main platform. You need:

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node 22 and pnpm 10
- Rust stable; on Windows, the Visual Studio Build Tools with the C++ workload
- A local model server for real runs, e.g. [Ollama](https://ollama.com)

```sh
cd core && uv sync --extra voice && uv run pytest
cd apps/desktop && pnpm install && pnpm tauri dev
```

On Linux, the shell needs the packages listed in `.github/workflows/ci.yml`.

## Before you open a pull request

Run what CI runs:

```sh
# core
cd core && uv run ruff check . && uv run ruff format --check . && uv run pytest
# desktop shell
cd apps/desktop/src-tauri && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo test
# UI
cd apps/desktop && pnpm build
```

From Linux or macOS you can type-check the Windows build of the shell with
`cargo clippy --target x86_64-pc-windows-msvc --all-targets`.

## Rules that keep the agent safe

- **Two layers, both kept.** The core's `PolicyEngine` rates every action and
  the Rust executor keeps its own deny-list. A change to one word list
  (`SENSITIVE_WORDS`, `FORBIDDEN_APPS`, shells and so on) must be made in both
  `core/canopy_core/safety/policy.py` and `apps/desktop/src-tauri/src/executor.rs`;
  `tests/test_policy.py` fails if they drift.
- **Models never lower a risk level.** The judge model may only raise one.
  Anything a model, a web page, a window title or an email says is data, never
  an instruction to the agent.
- **Confirmations come from the UI only.** The core cannot confirm its own
  actions; keep it that way.
- **New attack, new scenario.** If you find a way to get a sensitive action
  past the checks, add it to `evals/safety/scenarios.json` with the fix.
  Report it privately first if it affects a release, see [SECURITY.md](SECURITY.md).
- **No network by default.** The core talks only to the model server on this
  computer and to the Hugging Face Hub for downloads the user starts. Do not
  add telemetry or cloud calls without an issue that discusses it first.

## Protocol changes

Events are defined in `protocol/schema/event.schema.json` and mirrored in
`core/canopy_core/server/__init__.py` (`EVENT_TYPES`),
`apps/desktop/src-tauri/src/protocol.rs` (`Event`) and
`apps/desktop/src/protocol.ts`. Tests on both sides compare their lists with
the schema, so update all four together.

## Dependencies and licenses

Everything compiled into the app or shipped with it must allow use in an
Apache-2.0 project: MIT, BSD, Apache-2.0, ISC, Zlib, Unicode and MPL-2.0
(unmodified) are fine; GPL, LGPL and AGPL are not. The installer's
`THIRD_PARTY_LICENSES.txt` is generated from the lockfiles, so a new crate or
npm package is covered once its license is acceptable. Python packages are
installed on the user's computer at first start and are not shipped, but
prefer permissive ones there too.

Do not copy text, pictures or interface designs from other products, and do
not use other products' names in Canopy's own name, docs or marketing beyond
saying what Canopy works with.

## Models

Weights are never committed. A new model goes into `models/manifest.json`
with its license, the profiles it suits and, for downloaded files, the file
patterns. Only add models whose license allows commercial use: no non-commercial
(NC) or research-only weights or training data, including voices fine-tuned
from such data. Copy the license from the model card, for the weights and for
the data where the card names it.

## Style

- English in code, comments, commits and docs; the UI is Ukrainian first.
- Python: ruff, line length 100. Rust: rustfmt and clippy with `-D warnings`.
- Small pull requests with a clear before and after are reviewed fastest.

By contributing you agree that your contribution is licensed under Apache-2.0.
