"""The core's side of the protocol: one JSON object per line on stdin and stdout.

The desktop shell starts the core as a child process. Stdout carries protocol
lines only; logs go to stderr. Stage 0 answers messages without a model, so the
shell, the UI and the core can be tested end to end.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable
from typing import IO, Any

from canopy_core import __version__
from canopy_core.models import Profile, choose_profile, detect_hardware

EVENT_TYPES = frozenset(
    {
        "ready",
        "user_message",
        "action_request",
        "confirm_request",
        "confirm_response",
        "action_result",
        "stop",
        "agent_say",
        "error",
    }
)

# What the shell may send to the core.
INBOUND = frozenset({"user_message", "confirm_response", "action_result", "stop"})

Event = dict[str, Any]


class Server:
    def __init__(self, profile: Profile) -> None:
        self.profile = profile
        self.stopped = False
        self.approved: set[str] = set()

    def hello(self) -> Event:
        return {"type": "ready", "version": __version__, "profile": str(self.profile)}

    def handle_line(self, line: str) -> list[Event]:
        line = line.strip()
        if not line:
            return []
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return [{"type": "error", "message": "line is not JSON"}]
        if not isinstance(event, dict) or event.get("type") not in INBOUND:
            return [{"type": "error", "message": "unknown or outbound event type"}]
        return self.handle(event)

    def handle(self, event: Event) -> list[Event]:
        kind = event["type"]
        if kind == "stop":
            self.stopped = True
            self.approved.clear()
            return []
        if kind == "confirm_response":
            if event.get("approved") is True and isinstance(event.get("action_id"), str):
                self.approved.add(event["action_id"])
            return []
        if kind == "action_result":
            return []
        # user_message
        text = event.get("text")
        if not isinstance(text, str):
            return [{"type": "error", "message": "user_message needs text"}]
        self.stopped = False
        return [
            {
                "type": "agent_say",
                "text": (
                    f"Ядро на зв'язку, профіль {self.profile}. "
                    "Керування комп'ютером з'явиться на етапі 1."
                ),
            }
        ]


def serve(lines: Iterable[str], out: IO[str], server: Server) -> None:
    def write(event: Event) -> None:
        out.write(json.dumps(event, ensure_ascii=False) + "\n")
        out.flush()

    write(server.hello())
    for line in lines:
        for event in server.handle_line(line):
            write(event)


def main() -> None:
    profile = choose_profile(detect_hardware())
    print(f"canopy-core {__version__}: profile {profile}", file=sys.stderr)
    serve(sys.stdin, sys.stdout, Server(profile))
