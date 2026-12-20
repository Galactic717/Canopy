"""What the app's model window shows, and downloads started from it.

Two kinds of model:

* Chat models (hands, talker, judge) run in a local model server such as
  Ollama. Canopy only checks that the server offers the chosen name; getting
  the model is the server's job (for Ollama, `ollama pull <name>`).
* Speech models (stt, tts) are files that Canopy downloads itself and checks
  against the hashes the Hub lists.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from canopy_core.models.download import DownloadError, download, is_complete
from canopy_core.models.profiles import Hardware, Profile
from canopy_core.models.router import ModelEntry, ModelRouter, Role
from canopy_core.runtime import RuntimeConfig, is_served, served_models

CHAT_ROLES = (Role.HANDS, Role.TALKER, Role.JUDGE)
SPEECH_ROLES = (Role.STT, Role.TTS)

Event = dict[str, Any]


class ModelManager:
    def __init__(
        self,
        entries: list[ModelEntry],
        profile: Profile,
        hardware: Hardware,
        root: Path,
        emit: Callable[[Event], None],
        spawn: Callable[[Callable[[], None]], None] | None = None,
        on_ready: Callable[[ModelEntry], None] | None = None,
        fetch: Callable[..., Path] = download,
        served: Callable[[str], list[str] | None] = served_models,
    ) -> None:
        self.entries = entries
        self.router = ModelRouter(entries, profile)
        self.profile = profile
        self.hardware = hardware
        self.root = root
        self.emit = emit
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self.on_ready = on_ready
        self._fetch = fetch
        self._served = served
        self._busy: set[str] = set()
        self._lock = threading.Lock()

    # The snapshot -----------------------------------------------------------

    def _recommended(self, role: Role, language: str | None = None) -> str | None:
        """The profile's pick: its server name for chat models, its id for speech."""
        try:
            entry = self.router.pick(role, language)
        except LookupError:
            return None
        return entry.pull or entry.id

    def snapshot(self, config: RuntimeConfig) -> Event:
        served = self._served(config.base_url)
        roles = {}
        for role in CHAT_ROLES:
            selected = getattr(config, f"{role.value}_model")
            roles[role.value] = {
                "selected": selected,
                "recommended": self._recommended(role),
                "served": served is not None and is_served(selected, served),
            }
        recommended = {self._recommended(Role.STT)} | {
            self._recommended(Role.TTS, lang) for lang in ("uk", "en")
        }
        speech = []
        for e in self.entries:
            if e.role not in SPEECH_ROLES:
                continue
            with self._lock:
                busy = e.id in self._busy
            state = "downloading" if busy else ("ready" if is_complete(self.root, e) else "missing")
            speech.append(
                {
                    "id": e.id,
                    "role": e.role.value,
                    "languages": list(e.languages),
                    "license": e.license,
                    "size_mb": e.size_mb,
                    "recommended": e.id in recommended,
                    "pinned": e.revision is not None,
                    "state": state,
                }
            )
        return {
            "type": "models",
            "profile": str(self.profile),
            "hardware": {
                "ram_gb": round(self.hardware.ram_gb, 1),
                "gpu_vram_gb": round(self.hardware.gpu_vram_gb, 1),
            },
            "server": {
                "url": config.base_url,
                "reachable": served is not None,
                "models": sorted(served or []),
            },
            "roles": roles,
            "speech": speech,
        }

    # Downloads --------------------------------------------------------------

    def start_download(self, model_id: str) -> None:
        entry = next((e for e in self.entries if e.id == model_id), None)
        if entry is None or entry.role not in SPEECH_ROLES:
            self.emit(
                {
                    "type": "model_progress",
                    "id": model_id,
                    "state": "error",
                    "done": 0,
                    "total": 0,
                    "message": "Canopy завантажує сам лише голосові моделі зі свого списку.",
                }
            )
            return
        with self._lock:
            if model_id in self._busy:
                return
            self._busy.add(model_id)
        self.spawn(lambda: self._run(entry))

    def _run(self, entry: ModelEntry) -> None:
        last = [0.0, -1]  # time and percent of the last progress line

        def progress(model_id: str, done: int, total: int) -> None:
            pct = int(done * 100 / total) if total else 0
            now = time.monotonic()
            if pct != last[1] and now - last[0] >= 0.25:
                last[0], last[1] = now, pct
                self.emit(
                    {
                        "type": "model_progress",
                        "id": model_id,
                        "state": "downloading",
                        "done": done,
                        "total": total,
                    }
                )

        try:
            self._fetch(entry, self.root, progress=progress)
        except (DownloadError, OSError, ValueError) as exc:
            self.emit(
                {
                    "type": "model_progress",
                    "id": entry.id,
                    "state": "error",
                    "done": 0,
                    "total": 0,
                    "message": str(exc),
                }
            )
        else:
            self.emit(
                {"type": "model_progress", "id": entry.id, "state": "ready", "done": 0, "total": 0}
            )
            if self.on_ready:
                self.on_ready(entry)
        finally:
            with self._lock:
                self._busy.discard(entry.id)
