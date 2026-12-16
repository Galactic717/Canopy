"""Picks a model for each role from models/manifest.json."""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from canopy_core.models.profiles import Profile

DEFAULT_MANIFEST = Path(__file__).resolve().parents[3] / "models" / "manifest.json"


class Role(StrEnum):
    HANDS = "hands"
    TALKER = "talker"
    JUDGE = "judge"
    STT = "stt"
    TTS = "tts"


@dataclass(frozen=True)
class ModelEntry:
    id: str
    role: Role
    source: str
    license: str
    profiles: tuple[Profile, ...]
    languages: tuple[str, ...] = ()
    alternative: bool = False
    sha256: str | None = None


def load_manifest(path: Path = DEFAULT_MANIFEST) -> list[ModelEntry]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        ModelEntry(
            id=m["id"],
            role=Role(m["role"]),
            source=m["source"],
            license=m["license"],
            profiles=tuple(Profile(p) for p in m["profiles"]),
            languages=tuple(m.get("languages", ())),
            alternative=m.get("alternative", False),
            sha256=m.get("sha256"),
        )
        for m in data["models"]
    ]


class ModelRouter:
    def __init__(self, entries: list[ModelEntry], profile: Profile) -> None:
        self._entries = entries
        self.profile = profile

    def pick(self, role: Role, language: str | None = None) -> ModelEntry:
        """The primary model for a role on this profile (alternatives last)."""
        candidates = [
            e
            for e in self._entries
            if e.role == role
            and self.profile in e.profiles
            and (language is None or not e.languages or language in e.languages)
        ]
        if not candidates:
            raise LookupError(f"no {role} model for profile {self.profile}")
        candidates.sort(key=lambda e: e.alternative)
        return candidates[0]
