# canopy-core

The Python agent core of Canopy. It runs as a sidecar of the desktop app and
owns the voice pipeline, the orchestrator, the model router and the policy
engine. See [../docs/architecture.md](../docs/architecture.md).

```sh
uv sync
uv run pytest
uv run ruff check .
```
