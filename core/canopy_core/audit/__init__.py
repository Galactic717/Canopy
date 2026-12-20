"""Local, text-only action log. Frames and audio are never written here."""

from __future__ import annotations

import json
import time
from pathlib import Path

from canopy_core.actions import Action
from canopy_core.safety import Decision


class AuditLog:
    def __init__(self, path: Path) -> None:
        self._path = path

    def record(self, action: Action, decision: Decision, outcome: str) -> dict:
        entry = {
            "ts": round(time.time(), 3),
            "action_id": action.id,
            "kind": str(action.kind),
            "risk": decision.risk.label,
            "reason": decision.reason,
            "outcome": outcome,
        }
        if action.text is not None:
            # Typed text can be private; keep only its length.
            entry["text_len"] = len(action.text)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry
