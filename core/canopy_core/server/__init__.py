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
from typing import IO, Any

from canopy_core import __version__
from canopy_core.agent import Agent, Hands, ModelHands
from canopy_core.agent.loop import describe
from canopy_core.audit import AuditLog
from canopy_core.models import Profile, choose_profile, detect_hardware
from canopy_core.paths import data_dir
from canopy_core.runtime import ChatClient, RuntimeConfig
from canopy_core.voice import classify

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
        "listen",
        "transcript",
        "voice",
        "metrics",
    }
)

# What the shell may send to the core.
INBOUND = frozenset(
    {"user_message", "frame", "confirm_response", "action_result", "stop", "error", "listen"}
)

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
        self._write = emit
        self.voice = None  # a VoiceLoop once voice is running
        kwargs = {} if settle is None else {"settle": settle}
        self.agent = Agent(hands, self.emit, audit=audit, spawn=spawn, **kwargs)

    def emit(self, event: Event) -> None:
        self._write(event)
        if self.voice is not None:
            line = spoken(event)
            if line:
                self.voice.speak(line)

    # Voice -------------------------------------------------------------------

    def on_utterance(self, text: str) -> None:
        """A whole spoken turn from the voice loop."""
        self.emit({"type": "transcript", "text": text})
        if not self.agent.busy:
            self.agent.start(text)
            return
        kind = classify(text)
        if kind == "stop":
            self.agent.stop_by_user()
        elif kind == "resume":
            self.agent.resume()
        else:
            self.agent.add_instruction(text)

    def on_speech_start(self) -> None:
        self.agent.pause()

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
        elif kind == "listen":
            active = event.get("active") is True
            if active:
                self.agent.pause()
            if self.voice is not None:
                self.voice.set_held(active)


def spoken(event: Event) -> str | None:
    """What Canopy says aloud for an outgoing event, if anything."""
    kind = event.get("type")
    if kind == "agent_say":
        return event.get("text")
    if kind == "confirm_request":
        return (
            f"Потрібне ваше підтвердження: {event.get('summary')}. Натисніть «Дозволити» у вікні."
        )
    if kind == "action_request":
        try:
            from canopy_core.actions import Action

            return describe(Action.from_dict(event["action"]))
        except Exception:
            return None
    return None


def serve(lines: Iterable[str], server: Server) -> None:
    server.emit(server.hello())
    for line in lines:
        server.handle_line(line)


def main() -> None:
    # The protocol is UTF-8 on every platform; Windows pipes default to the
    # ANSI code page, which cannot carry Ukrainian text.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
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
    server = Server(profile, hands, Writer(sys.stdout), audit=audit)
    server.emit(server.hello())
    start_voice(server, profile)
    for line in sys.stdin:
        server.handle_line(line)


def start_voice(server: Server, profile: Profile) -> None:
    """Start the voice loop if it is wanted and its models are on disk."""
    mode = os.environ.get("CANOPY_VOICE", "ptt")
    if mode == "off":
        server.emit({"type": "voice", "state": "off", "message": "Голос вимкнено."})
        return
    from canopy_core.models.download import is_complete, model_dir
    from canopy_core.models.router import ModelRouter, Role, load_manifest
    from canopy_core.paths import models_dir

    router = ModelRouter(load_manifest(), profile)
    stt, uk, en = router.pick(Role.STT), router.pick(Role.TTS, "uk"), router.pick(Role.TTS, "en")
    root = models_dir()
    missing = [e.id for e in (stt, uk) if not is_complete(root, e)]
    if missing:
        server.emit(
            {
                "type": "voice",
                "state": "off",
                "message": "Голосові моделі ще не завантажені. Виконайте в папці core: "
                "uv run python -m canopy_core.models download",
            }
        )
        return
    try:
        from canopy_core.voice.pipeline import VoiceLoop
    except ImportError:
        server.emit(
            {
                "type": "voice",
                "state": "off",
                "message": "Для голосу потрібні додаткові пакети: uv sync --extra voice",
            }
        )
        return
    loop = VoiceLoop(
        stt_dir=model_dir(root, stt),
        uk_voice_dir=model_dir(root, uk),
        en_voice_dir=model_dir(root, en) if is_complete(root, en) else None,
        on_utterance=server.on_utterance,
        on_speech_start=server.on_speech_start,
        mode="always" if mode == "always" else "ptt",
    )
    if not loop.start():
        server.emit(
            {"type": "voice", "state": "off", "message": f"Голос не запустився: {loop.error}"}
        )
        return
    server.voice = loop
    server.emit({"type": "voice", "state": loop.mode, "message": "Голос готовий."})
