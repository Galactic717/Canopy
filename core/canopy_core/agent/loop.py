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
from canopy_core.agent.hands import FrameInfo, Hands, StepError
from canopy_core.audit import AuditLog
from canopy_core.runtime import ModelServerError
from canopy_core.safety import Decision, PolicyEngine

Event = dict[str, Any]

MAX_STEPS = 25
MAX_FAILURES = 3
SETTLE_SECONDS = 0.5
MAX_WAIT_MS = 5000


def _summary(action: Action) -> str:
    target = action.target
    name = target.name if target and target.name else None
    if action.kind == ActionKind.TYPE:
        return f"Ввести текст ({len(action.text or '')} символів)"
    if action.kind == ActionKind.KEY:
        return "Натиснути " + "+".join(action.keys)
    if action.kind == ActionKind.OPEN_APP:
        return f"Відкрити {action.app}"
    where = f" «{name}»" if name else (f" у точці {target.x:.0f}, {target.y:.0f}" if target else "")
    return f"{action.kind}{where}" + (f": {action.reason}" if action.reason else "")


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
        self.history: list[str] = []
        self.steps = 0
        self.failures = 0
        self.session = 0 if not hasattr(self, "session") else self.session + 1
        self.waiting_frame: str | None = None
        self.pending: tuple[Action, Decision] | None = None
        self.in_flight: tuple[Action, Decision] | None = None

    @property
    def busy(self) -> bool:
        return self.goal is not None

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
            self._request_frame()

    def stop(self) -> None:
        with self._lock:
            self._reset()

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
                )
            except (KeyError, TypeError, ValueError):
                self._finish("error", "Оболонка надіслала пошкоджений знімок екрана.")
                return
            session = self.session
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
            if ok:
                self.history.append(f"{_summary(action)}: done")
            else:
                self.failures += 1
                self.history.append(f"{_summary(action)}: failed ({error})")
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
            session = self.session
        self.spawn(lambda: self._next_frame(session))

    # Internal ----------------------------------------------------------------

    def _next_frame(self, session: int) -> None:
        time.sleep(self.settle)
        with self._lock:
            if self.session == session and self.busy:
                self._request_frame()

    def _request_frame(self) -> None:
        self.waiting_frame = f"s{self.session}-f{self.steps}-{len(self.history)}"
        self.emit({"type": "frame_request", "id": self.waiting_frame})

    def _think(self, session: int, goal: str, history: list[str], frame: FrameInfo) -> None:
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
            if step.done is not None:
                self._finish("done", step.done)
                return
            self.steps += 1
            raw = dict(step.action or {})
            raw["id"] = f"s{session}-a{self.steps}"
            if step.thought and "reason" not in raw:
                raw["reason"] = step.thought[:200]
            if raw.get("kind") == "wait":
                raw["ms"] = min(int(raw.get("ms", 0) or 0), MAX_WAIT_MS)
            try:
                action = Action.from_dict(raw)
            except (ActionError, TypeError, ValueError) as exc:
                self.failures += 1
                self.history.append(f"invalid action ({exc})")
                if self.failures >= MAX_FAILURES:
                    self._finish(
                        "error", "Модель кілька разів запропонувала неправильну дію, я зупинився."
                    )
                else:
                    self._request_frame()
                return
            decision = self.policy.decide(action, context=goal)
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
                        "summary": _summary(action),
                    }
                )
                return
            self._send(action, decision)

    def _send(self, action: Action, decision: Decision) -> None:
        self.in_flight = (action, decision)
        self.emit(
            {"type": "action_request", "action": action.to_dict(), "risk": decision.risk.label}
        )

    def _finish(self, reason: str, text: str) -> None:
        self.emit({"type": "agent_say", "text": text})
        self.emit({"type": "stop", "reason": reason})
        self._reset()

    def _log(self, action: Action, decision: Decision, outcome: str) -> None:
        if self.audit is not None:
            try:
                self.audit.record(action, decision, outcome)
            except OSError:
                pass
