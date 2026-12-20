"""The core's side of the protocol: one JSON object per line on stdin and stdout.

The desktop shell starts the core as a child process. Stdout carries protocol
lines only; logs go to stderr.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections.abc import Callable, Iterable
from typing import IO, Any

from canopy_core import __version__, settings
from canopy_core.agent import Agent, Hands, ModelHands
from canopy_core.agent.loop import describe
from canopy_core.agent.talker import ModelTalker, RuleTalker, Talker
from canopy_core.audit import AuditLog
from canopy_core.models import Profile, choose_profile, detect_hardware
from canopy_core.models.manager import ModelManager
from canopy_core.paths import data_dir
from canopy_core.runtime import ChatClient, RuntimeConfig
from canopy_core.safety import PolicyEngine
from canopy_core.safety.judge import ModelJudge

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
        "models_request",
        "models",
        "model_download",
        "model_progress",
        "settings_update",
    }
)

# What the shell may send to the core.
INBOUND = frozenset(
    {
        "user_message",
        "frame",
        "confirm_response",
        "action_result",
        "stop",
        "error",
        "listen",
        "models_request",
        "model_download",
        "settings_update",
    }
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
        talker: Talker | None = None,
        policy: PolicyEngine | None = None,
        config: RuntimeConfig | None = None,
        models: ModelManager | None = None,
        parts: dict[str, Any] | None = None,
        build_config: Callable[[dict[str, str]], RuntimeConfig] | None = None,
    ) -> None:
        self.profile = profile
        self._write = emit
        self.talker = talker or RuleTalker()
        self.generation = 0  # bumped by every stop, so a late route cannot restart a task
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self.voice = None  # a VoiceLoop once voice is running
        self.held = False  # push-to-talk is down
        self.released_at = float("-inf")  # when push-to-talk last came up
        self.config = config or RuntimeConfig()
        self.models = models
        # The objects that talk to the model server, by role; settings changes reach them here.
        self.parts = parts or {}
        # Saved settings -> the config in effect (profile defaults and env included).
        self.build_config = build_config or RuntimeConfig.from_env
        kwargs = {} if settle is None else {"settle": settle}
        self.agent = Agent(hands, self.emit, policy=policy, audit=audit, spawn=spawn, **kwargs)

    def emit(self, event: Event) -> None:
        self._write(event)
        if self.voice is not None:
            line = spoken(event)
            if line:
                self.voice.speak(line)

    # Voice -------------------------------------------------------------------

    # A turn often ends a moment after the key comes up.
    PTT_GRACE = 5.0

    def heard_with_push_to_talk(self) -> bool:
        """Whether speech can be trusted to come from the user at the keyboard.

        In always-on mode the microphone also hears speakers: a video call or a
        video can play "open this page" (shown against a commercial agent in
        December 2026). Such speech may stop, pause or ask, but it starts no
        task and changes no running one unless push-to-talk is held.
        """
        mode = getattr(self.voice, "mode", "ptt")
        if mode != "always":
            return True  # the microphone is open only while the key is held
        return self.held or time.monotonic() - self.released_at < self.PTT_GRACE

    def on_utterance(self, text: str) -> None:
        """A whole spoken turn from the voice loop."""
        self.emit({"type": "transcript", "text": text})
        self.user_text(text, spoken=True, trusted=self.heard_with_push_to_talk())

    def user_text(self, text: str, spoken: bool = False, trusted: bool = True) -> None:
        """Route what the user said or typed. A model talker runs off the reading thread."""
        state, generation = self.agent.state(), self.generation
        if isinstance(self.talker, RuleTalker):
            self._route(text, state, spoken, generation, trusted)
        else:
            self.spawn(lambda: self._route(text, state, spoken, generation, trusted))

    def _route(self, text: str, state, spoken: bool, generation: int, trusted: bool = True) -> None:
        route = self.talker.route(text, state)
        if generation != self.generation:
            return  # the user stopped everything while the talker was thinking
        agent = self.agent
        if route.kind == "stop":
            agent.stop_by_user()
        elif route.kind == "resume":
            agent.resume()
        elif route.kind in ("question", "chat"):
            if route.reply:
                self.emit({"type": "agent_say", "text": route.reply})
            if spoken:
                agent.resume()  # talking paused the hands; a question does not stop them
        elif not trusted:
            self.emit(
                {
                    "type": "agent_say",
                    "text": "Я чую завдання, але без кнопки не виконую його: це міг бути звук "
                    "з динаміків. Утримуйте Ctrl+Alt+Space і повторіть або напишіть.",
                }
            )
            if agent.busy:
                agent.resume()
        elif route.kind == "correction" and agent.busy:
            agent.add_instruction(text)
        elif agent.busy:
            agent.start(text)  # refuses politely: one task at a time
            agent.resume()
        else:
            agent.start(text)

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
                self.user_text(text.strip())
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
            self.generation += 1
            self.agent.stop()
        elif kind == "error":
            self.agent.on_frame_error(str(event.get("message", "")))
        elif kind == "models_request":
            self.send_models()
        elif kind == "model_download":
            if self.models is not None and isinstance(event.get("id"), str):
                self.models.start_download(event["id"])
        elif kind == "settings_update":
            self.update_settings(event.get("settings"))
        elif kind == "listen":
            active = event.get("active") is True
            if self.held and not active:
                self.released_at = time.monotonic()
            self.held = active
            if active:
                self.agent.pause()
            if self.voice is not None:
                self.voice.set_held(active)

    # Models and settings -----------------------------------------------------

    def send_models(self) -> None:
        """The model window's picture. Asking the model server can take seconds."""
        if self.models is None:
            self.emit({"type": "error", "message": "менеджер моделей недоступний"})
            return
        models, config = self.models, self.config
        self.spawn(lambda: self.emit(models.snapshot(config)))

    def update_settings(self, values: object) -> None:
        if not isinstance(values, dict) or not values:
            self.emit({"type": "error", "message": "settings_update needs settings"})
            return
        try:
            saved = settings.save(values)
        except (settings.SettingsError, OSError) as exc:
            self.emit({"type": "error", "message": f"Налаштування не збережено: {exc}"})
            return
        self.apply(self.build_config(saved))
        self.send_models()

    def apply(self, config: RuntimeConfig) -> None:
        """Point the running hands, talker and judge at the new models and server."""
        self.config = config
        for role, part in self.parts.items():
            if part is None:
                continue
            if hasattr(part, "model"):
                part.model = getattr(config, f"{role}_model")
            if role == "hands" and hasattr(part, "coords"):
                part.coords = config.coords
            client = getattr(part, "client", None)
            if client is not None and hasattr(client, "base_url"):
                client.base_url = config.base_url.rstrip("/")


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
    from canopy_core.models.router import ModelRouter, load_manifest

    hardware = detect_hardware()
    profile = choose_profile(hardware)
    manifest = load_manifest()
    router = ModelRouter(manifest, profile)

    def build_config(saved: dict[str, str]) -> RuntimeConfig:
        return RuntimeConfig.from_env(saved, router.defaults(), router.coords_for)

    config = build_config(settings.load())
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
    talker: Talker = RuleTalker()
    if os.environ.get("CANOPY_TALKER", "on") != "off":
        talker = ModelTalker(ChatClient(config.base_url, 20.0), config.talker_model)
    judge = None
    if os.environ.get("CANOPY_JUDGE", "on") != "off":
        judge = ModelJudge(ChatClient(config.base_url, 15.0), config.judge_model)
    allowed = tuple(os.environ.get("CANOPY_ALLOWED_APPS", "").split(","))
    policy = PolicyEngine(judge=judge, allowed_apps=allowed)
    from canopy_core.paths import models_dir

    writer = Writer(sys.stdout)
    server = Server(
        profile,
        hands,
        writer,
        audit=audit,
        talker=talker,
        policy=policy,
        config=config,
        build_config=build_config,
        parts={
            "hands": hands,
            "talker": talker if isinstance(talker, ModelTalker) else None,
            "judge": judge,
        },
    )

    def voice_models_ready(_entry) -> None:
        if server.voice is None:
            start_voice(server, profile, quiet_if_missing=True)

    server.models = ModelManager(
        manifest,
        profile,
        hardware,
        models_dir(),
        server.emit,
        on_ready=voice_models_ready,
    )
    server.emit(server.hello())
    start_voice(server, profile)
    for line in sys.stdin:
        server.handle_line(line)


def start_voice(server: Server, profile: Profile, quiet_if_missing: bool = False) -> None:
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
        if quiet_if_missing:
            return  # another download is still running
        server.emit(
            {
                "type": "voice",
                "state": "off",
                "message": "Голосові моделі ще не завантажені. Завантажте їх у вікні «Моделі».",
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
