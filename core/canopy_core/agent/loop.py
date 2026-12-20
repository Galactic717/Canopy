"""The agent loop: screenshot → hands model → policy → action → result → repeat.

All protocol events go out through `emit`. Model calls run through `spawn`
so the server can keep reading stop events while the model thinks; tests pass
a `spawn` that runs the call at once.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from canopy_core.actions import Action, ActionError, ActionKind
from canopy_core.agent.hands import Element, FrameInfo, Hands, StepError
from canopy_core.audit import AuditLog
from canopy_core.runtime import ModelServerError
from canopy_core.safety import Context, Decision, PolicyEngine

Event = dict[str, Any]

MAX_STEPS = 25
MAX_FAILURES = 3
SETTLE_SECONDS = 0.15
# After an action that should change the screen, look again this many times
# (RECHECK_SECONDS apart) before asking the model about an unchanged screen.
RECHECKS = 4
RECHECK_SECONDS = 0.25
CHANGES_SCREEN = (
    ActionKind.CLICK,
    ActionKind.DOUBLE_CLICK,
    ActionKind.KEY,
    ActionKind.OPEN_APP,
    ActionKind.TYPE,
)
MAX_WAIT_MS = 5000


def describe(action: Action) -> str:
    """A short Ukrainian line for the transcript, the voice and confirmation cards."""
    target = action.target
    name = f" «{target.name}»" if target and target.name else ""
    kind = action.kind
    if kind == ActionKind.TYPE:
        return f"Ввожу текст ({len(action.text or '')} символів)"
    if kind == ActionKind.KEY:
        return "Натискаю " + "+".join(action.keys)
    if kind == ActionKind.OPEN_APP:
        return f"Відкриваю {action.app}"
    if kind == ActionKind.SCROLL:
        return "Прокручую сторінку"
    if kind == ActionKind.WAIT:
        return "Чекаю"
    if kind == ActionKind.DRAG:
        return "Перетягую"
    if kind == ActionKind.ZOOM:
        return "Придивляюся"
    verb = "Двічі клацаю" if kind == ActionKind.DOUBLE_CLICK else "Клацаю"
    return verb + (name or (f" у точці {target.x:.0f}, {target.y:.0f}" if target else ""))


class Agent:
    def __init__(
        self,
        hands: Hands,
        emit: Callable[[Event], None],
        policy: PolicyEngine | None = None,
        audit: AuditLog | None = None,
        spawn: Callable[[Callable[[], None]], None] | None = None,
        settle: float = SETTLE_SECONDS,
        max_steps: int = MAX_STEPS,
    ) -> None:
        self.hands = hands
        self.emit = emit
        self.policy = policy or PolicyEngine()
        self.audit = audit
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self.settle = settle
        self.max_steps = max_steps
        self._lock = threading.RLock()
        self._reset()

    def _reset(self) -> None:
        self.goal: str | None = None
        self.user_words = ""  # the goal and every correction, verbatim
        self.history: list[str] = []
        self.steps = 0
        self.failures = 0
        self.session = 0 if not hasattr(self, "session") else self.session + 1
        self.waiting_frame: str | None = None
        self.paused = False
        self.resume_needed = False
        self.pending: tuple[Action, Decision] | None = None
        self.in_flight: tuple[Action, Decision] | None = None
        self.queue: list[dict[str, Any]] = []  # actions the model sent ahead
        self.frame: FrameInfo | None = None  # the screen the current plan was made on
        self.hash_before: str | None = None
        self.last_kind: ActionKind | None = None
        self.rechecks = 0
        self.timing: dict[str, float] = {}

    @property
    def busy(self) -> bool:
        return self.goal is not None

    def state(self):
        """What the talker may know about the running task."""
        from canopy_core.agent.talker import TaskState

        with self._lock:
            if not self.busy:
                return TaskState(running=False)
            return TaskState(running=True, goal=self.goal or "", steps=tuple(self.history[-6:]))

    # Events from the shell ---------------------------------------------------

    def start(self, goal: str) -> None:
        with self._lock:
            if self.busy:
                self.emit(
                    {
                        "type": "agent_say",
                        "text": "Я ще виконую попереднє завдання. Зупиніть його, щоб почати нове.",
                    }
                )
                return
            self._reset()
            self.goal = goal
            self.user_words = goal
            self._request_frame()

    def stop(self) -> None:
        with self._lock:
            self._reset()

    def stop_by_user(self) -> None:
        """The user said stop: end the task and tell the shell."""
        with self._lock:
            if self.busy:
                self._finish("user_input", "Зупинився.")

    def pause(self) -> None:
        """The user started talking: finish the action in flight, then hold."""
        with self._lock:
            if self.busy:
                self.paused = True

    def resume(self) -> None:
        with self._lock:
            if not self.busy or not self.paused:
                return
            self.paused = False
            idle = not (self.waiting_frame or self.pending or self.in_flight)
            if self.resume_needed and idle:
                self.resume_needed = False
                self._request_frame()

    def add_instruction(self, text: str) -> None:
        """The user said something while the task runs: take it into account and go on."""
        with self._lock:
            if not self.busy:
                return
            self.goal = f"{self.goal}\nThe user added: {text}"
            self.user_words = f"{self.user_words}\n{text}"
            self.history.append(f"the user said: {text}")
        self.resume()

    def on_frame(self, event: Event) -> None:
        with self._lock:
            if not self.busy or event.get("id") != self.waiting_frame:
                return
            self.waiting_frame = None
            try:
                screen = event["screen"]
                frame = FrameInfo(
                    png_base64=event["png_base64"],
                    width=int(event["width"]),
                    height=int(event["height"]),
                    screen=(screen["x"], screen["y"], screen["width"], screen["height"]),
                    hash=str(event.get("hash", "")),
                    window=str(event.get("window", ""))[:120],
                    elements=tuple(Element.from_dict(e) for e in event.get("elements", [])),
                )
            except (KeyError, TypeError, ValueError):
                self._finish("error", "Оболонка надіслала пошкоджений знімок екрана.")
                return
            session = self.session
            unchanged = bool(frame.hash) and frame.hash == self.hash_before
            if unchanged and self.last_kind in CHANGES_SCREEN and self.rechecks < RECHECKS:
                # The app may still be reacting; look again before asking the model.
                self.rechecks += 1
                self.spawn(lambda: self._next_frame(session, RECHECK_SECONDS))
                return
            self.rechecks = 0
            self.timing["frame"] = time.monotonic()
            goal, history = self.goal, list(self.history)
        self.spawn(lambda: self._think(session, goal, history, frame))

    def on_frame_error(self, message: str) -> None:
        with self._lock:
            if (
                self.busy
                and self.waiting_frame
                and message.startswith(f"frame {self.waiting_frame}")
            ):
                self._finish(
                    "error", "Не вдалося зробити знімок екрана. Перевірте дозвіл «Запис екрана»."
                )

    def on_confirm(self, action_id: str, approved: bool) -> None:
        with self._lock:
            if not self.pending or self.pending[0].id != action_id:
                return
            action, decision = self.pending
            self.pending = None
            if not approved:
                self._log(action, decision, "declined")
                self._finish("user_input", "Добре, цього не роблю. Завдання зупинено.")
                return
            self._send(action, decision)

    def on_result(self, action_id: str, ok: bool, error: str | None) -> None:
        with self._lock:
            if not self.in_flight or self.in_flight[0].id != action_id:
                return
            action, decision = self.in_flight
            self.in_flight = None
            self._log(action, decision, "ok" if ok else f"failed: {error}")
            self._metrics(action)
            if ok:
                self.history.append(f"{describe(action)}: done")
            else:
                self.queue = []  # the plan no longer holds
                self.failures += 1
                self.history.append(f"{describe(action)}: failed ({error})")
                if error and "Stopped" in error:
                    return
                if self.failures >= MAX_FAILURES:
                    self._finish("error", "Кілька дій поспіль не вдалися, тому я зупинився.")
                    return
            if self.steps >= self.max_steps:
                self._finish(
                    "step_limit", f"Я зробив {self.steps} кроків і зупинився, щоб ви перевірили."
                )
                return
            if self.queue and not self.paused:
                # A step the model planned ahead: no new look or model call.
                self.timing = {"request": time.monotonic()}
                self._dispatch(self.queue.pop(0), "")
                return
            self.queue = []
            session = self.session
        self.spawn(lambda: self._next_frame(session))

    # Internal ----------------------------------------------------------------

    def _next_frame(self, session: int, delay: float | None = None) -> None:
        time.sleep(self.settle if delay is None else delay)
        with self._lock:
            if self.session != session or not self.busy:
                return
            if self.paused:
                self.resume_needed = True
                return
            self._request_frame()

    def _request_frame(self) -> None:
        self.timing = {"request": time.monotonic()}
        self.waiting_frame = f"s{self.session}-f{self.steps}-{len(self.history)}-{self.rechecks}"
        self.emit({"type": "frame_request", "id": self.waiting_frame})

    def _think(self, session: int, goal: str, history: list[str], frame: FrameInfo) -> None:
        started = time.monotonic()
        try:
            step = self.hands.decide(goal, history, frame)
        except ModelServerError as exc:
            with self._lock:
                if self.session == session:
                    self._finish(
                        "error",
                        "Не вдалося зв'язатися з локальною моделлю. Перевірте, що Ollama "
                        f"або інший сервер запущено ({exc}).",
                    )
            return
        except StepError as exc:
            with self._lock:
                if self.session != session:
                    return
                self.failures += 1
                self.history.append(f"invalid reply from the model ({exc})")
                if self.failures >= MAX_FAILURES:
                    self._finish("error", "Модель кілька разів відповіла незрозуміло, я зупинився.")
                else:
                    self._request_frame()
            return

        with self._lock:
            if self.session != session or not self.busy:
                return  # stopped while the model was thinking
            if self.paused:
                # The screen may change while the user talks; decide again later.
                self.resume_needed = True
                return
            if step.done is not None:
                self._finish("done", step.done)
                return
            self.timing["think_start"], self.timing["think_end"] = started, time.monotonic()
            self.frame = frame
            self.hash_before = frame.hash or None
            actions = step.actions
            self.queue = actions[1:]
            self._dispatch(actions[0], step.thought, first=True)

    def _dispatch(self, raw: dict[str, Any], thought: str, first: bool = False) -> None:
        """Validate one planned action, check it, and send or hold it for confirmation."""
        goal = self.goal or ""
        self.steps += 1
        raw = dict(raw)
        raw["id"] = f"s{self.session}-a{self.steps}"
        if thought and "reason" not in raw:
            raw["reason"] = thought[:200]
        if raw.get("kind") == "wait":
            raw["ms"] = min(int(raw.get("ms", 0) or 0), MAX_WAIT_MS)
        try:
            action = Action.from_dict(raw)
        except (ActionError, TypeError, ValueError) as exc:
            self.queue = []
            self.failures += 1
            self.history.append(f"invalid action ({exc})")
            if self.failures >= MAX_FAILURES:
                self._finish(
                    "error", "Модель кілька разів запропонувала неправильну дію, я зупинився."
                )
            else:
                self._request_frame()
            return
        # The look showed a password box in focus and nothing has moved the
        # focus since. (The shell checks the focused field again before typing.)
        focused_password = (
            first
            and action.kind == ActionKind.TYPE
            and self.frame is not None
            and self.frame.focused_password
        )
        context = Context(
            goal=goal,
            user_words=self.user_words,
            window=self.frame.window if self.frame else "",
            steps=tuple(self.history[-5:]),
            focused_password=focused_password,
        )
        decision = self.policy.decide(action, context)
        if not decision.allowed:
            self._log(action, decision, "refused")
            self._finish("policy", f"Цю дію я не виконую: {decision.reason}.")
            return
        if decision.needs_confirmation:
            self.pending = (action, decision)
            self.emit(
                {
                    "type": "confirm_request",
                    "action": action.to_dict(),
                    "summary": describe(action),
                    "why": decision.reason,
                    "window": context.window,
                }
            )
            return
        self._send(action, decision)

    def _send(self, action: Action, decision: Decision) -> None:
        self.in_flight = (action, decision)
        self.last_kind = action.kind
        self.timing["act"] = time.monotonic()
        self.emit(
            {"type": "action_request", "action": action.to_dict(), "risk": decision.risk.label}
        )

    def _finish(self, reason: str, text: str) -> None:
        self.emit({"type": "agent_say", "text": text})
        self.emit({"type": "stop", "reason": reason})
        self._reset()

    def _metrics(self, action: Action) -> None:
        t, now = self.timing, time.monotonic()

        def ms(a: str, b: str | None) -> int | None:
            end = now if b is None else t.get(b)
            return round((end - t[a]) * 1000) if a in t and end is not None else None

        self.emit(
            {
                "type": "metrics",
                "step": self.steps,
                "action_id": action.id,
                "look_ms": ms("request", "frame"),
                "think_ms": ms("think_start", "think_end"),
                "act_ms": ms("act", None),
                "total_ms": ms("request", None),
            }
        )

    def _log(self, action: Action, decision: Decision, outcome: str) -> None:
        if self.audit is not None:
            try:
                self.audit.record(action, decision, outcome)
            except OSError:
                pass
