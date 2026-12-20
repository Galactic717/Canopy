"""Turns speech events into whole utterances, without depending on Pipecat.

A user turn can produce several transcripts, and the end-of-turn signal can
arrive before or after the last of them. The collector joins the transcripts
and hands one utterance over once the user stopped and nothing new came for
`settle` seconds.
"""

from __future__ import annotations

import re
from collections.abc import Callable

STOP_WORDS = re.compile(
    r"^\W*(стоп|зупинись|зупини|зупиняйся|скасуй|відміна|досить|stop|cancel|halt)\W*$",
    re.IGNORECASE,
)
RESUME_WORDS = re.compile(r"^\W*(продовжуй|далі|продовж|continue|go on|resume)\W*$", re.IGNORECASE)


def classify(text: str) -> str:
    """'stop', 'resume' or 'say' for one utterance."""
    if STOP_WORDS.match(text):
        return "stop"
    if RESUME_WORDS.match(text):
        return "resume"
    return "say"


class TurnCollector:
    def __init__(
        self,
        on_utterance: Callable[[str], None],
        on_speech_start: Callable[[], None],
        schedule: Callable[[float, Callable[[], None]], object],
        cancel: Callable[[object], None],
        settle: float = 0.4,
    ) -> None:
        self._on_utterance = on_utterance
        self._on_speech_start = on_speech_start
        self._schedule = schedule
        self._cancel = cancel
        self._settle = settle
        self._parts: list[str] = []
        self._speaking = False
        self._timer: object | None = None

    def speech_started(self) -> None:
        self._speaking = True
        self._stop_timer()
        self._on_speech_start()

    def speech_stopped(self) -> None:
        self._speaking = False
        self._arm()

    def transcript(self, text: str) -> None:
        text = text.strip()
        if text:
            self._parts.append(text)
        if not self._speaking:
            self._arm()

    def _arm(self) -> None:
        self._stop_timer()
        self._timer = self._schedule(self._settle, self._flush)

    def _stop_timer(self) -> None:
        if self._timer is not None:
            self._cancel(self._timer)
            self._timer = None

    def _flush(self) -> None:
        self._timer = None
        if self._speaking or not self._parts:
            return
        text = " ".join(self._parts)
        self._parts = []
        self._on_utterance(text)
