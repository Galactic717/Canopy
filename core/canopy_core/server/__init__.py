"""The core's side of the protocol: one JSON object per line on stdin and stdout.

The desktop shell starts the core as a child process. Stdout carries protocol
lines only; logs go to stderr.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import IO, Any

from canopy_core import __version__
from canopy_core.agent import Agent, Hands, ModelHands
from canopy_core.audit import AuditLog
from canopy_core.models import Profile, choose_profile, detect_hardware
from canopy_core.runtime import ChatClient, RuntimeConfig

EVENT_TYPES = frozenset(
    {
        "ready",
        "user_message",
        "frame_request",
        "frame",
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
INBOUND = frozenset({"user_message", "frame", "confirm_response", "action_result", "stop", "error"})

Event = dict[str, Any]


class Writer:
    """Writes events as lines; safe to call from the agent's worker threads."""

    def __init__(self, out: IO[str]) -> None:
        self._out = out
        self._lock = threading.Lock()

    def __call__(self, event: Event) -> None:
        line = json.dumps(event, ensure_ascii=False)
        with self._lock:
            self._out.write(line + "\n")
            self._out.flush()


class Server:
    def __init__(
        self,
        profile: Profile,
        hands: Hands,
        emit: Callable[[Event], None],
        audit: AuditLog | None = None,
        spawn: Callable[[Callable[[], None]], None] | None = None,
        settle: float | None = None,
    ) -> None:
        self.profile = profile
        self.emit = emit
        kwargs = {} if settle is None else {"settle": settle}
        self.agent = Agent(hands, emit, audit=audit, spawn=spawn, **kwargs)

    def hello(self) -> Event:
        return {"type": "ready", "version": __version__, "profile": str(self.profile)}

    def handle_line(self, line: str) -> None:
        line = line.strip()
        if not line:
            return
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            self.emit({"type": "error", "message": "line is not JSON"})
            return
        if not isinstance(event, dict) or event.get("type") not in INBOUND:
            self.emit({"type": "error", "message": "unknown or outbound event type"})
            return
        self.handle(event)

    def handle(self, event: Event) -> None:
        kind = event["type"]
        if kind == "user_message":
            text = event.get("text")
            if isinstance(text, str) and text.strip():
                self.agent.start(text.strip())
            else:
                self.emit({"type": "error", "message": "user_message needs text"})
        elif kind == "frame":
            self.agent.on_frame(event)
        elif kind == "confirm_response":
            if isinstance(event.get("action_id"), str):
                self.agent.on_confirm(event["action_id"], event.get("approved") is True)
        elif kind == "action_result":
            if isinstance(event.get("action_id"), str):
                self.agent.on_result(
                    event["action_id"], event.get("ok") is True, event.get("error")
                )
        elif kind == "stop":
            self.agent.stop()
        elif kind == "error":
            self.agent.on_frame_error(str(event.get("message", "")))


def serve(lines: Iterable[str], server: Server) -> None:
    server.emit(server.hello())
    for line in lines:
        server.handle_line(line)


def data_dir() -> Path:
    if "CANOPY_DATA_DIR" in os.environ:
        return Path(os.environ["CANOPY_DATA_DIR"])
    if sys.platform == "win32" and "APPDATA" in os.environ:
        return Path(os.environ["APPDATA"]) / "Canopy"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Canopy"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "canopy"


def main() -> None:
    profile = choose_profile(detect_hardware())
    config = RuntimeConfig.from_env()
    hands = ModelHands(
        ChatClient(config.base_url, config.timeout),
        config.hands_model,
        config.coords,
        platform=sys.platform,
    )
    print(
        f"canopy-core {__version__}: profile {profile}, hands {config.hands_model} "
        f"at {config.base_url}",
        file=sys.stderr,
    )
    audit = AuditLog(data_dir() / "audit.jsonl")
    serve(sys.stdin, Server(profile, hands, Writer(sys.stdout), audit=audit))
