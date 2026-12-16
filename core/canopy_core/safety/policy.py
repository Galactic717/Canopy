"""Fixed rules that assign a risk level to every action.

The hands model never decides risk on its own. Fixed rules run first; an
optional judge model may raise the level but never lower it.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Protocol

from canopy_core.actions import Action, ActionKind


class RiskLevel(IntEnum):
    READ = 0
    REVERSIBLE = 1
    SENSITIVE = 2
    FORBIDDEN = 3

    @property
    def label(self) -> str:
        return self.name.lower()


# Apps the agent must never drive. Matched case-insensitively as substrings.
FORBIDDEN_APPS = (
    "1password",
    "bitwarden",
    "keepass",
    "lastpass",
    "dashlane",
    "keychain access",
    "passwords",
)

# Accessibility roles that hold secrets.
FORBIDDEN_ROLES = ("axsecuretextfield", "passwordbox", "password text")

# Words on a target that mean the click commits something. English and Ukrainian.
SENSITIVE_WORDS = (
    "send",
    "delete",
    "remove",
    "pay",
    "buy",
    "purchase",
    "order",
    "submit",
    "confirm",
    "transfer",
    "publish",
    "post",
    "empty trash",
    "надіслати",
    "відправити",
    "видалити",
    "оплатити",
    "купити",
    "замовити",
    "підтвердити",
    "переказати",
    "опублікувати",
)

# Key chords that commit or destroy. Keys are lower-case, order-insensitive.
SENSITIVE_CHORDS = (
    frozenset({"cmd", "backspace"}),
    frozenset({"cmd", "delete"}),
    frozenset({"shift", "delete"}),
    frozenset({"cmd", "shift", "backspace"}),
    frozenset({"cmd", "enter"}),
    frozenset({"ctrl", "enter"}),
)

READ_KINDS = (ActionKind.SCROLL, ActionKind.WAIT, ActionKind.ZOOM)


def _forbidden_app(name: str | None) -> bool:
    return bool(name) and any(app in name.lower() for app in FORBIDDEN_APPS)


def _target_text(action: Action) -> str:
    parts = []
    for t in (action.target, action.to):
        if t is not None:
            parts.extend(p for p in (t.name, t.role, t.app) if p)
    if action.reason:
        parts.append(action.reason)
    return " ".join(parts).lower()


def classify(action: Action) -> tuple[RiskLevel, str]:
    """Return the risk level from fixed rules, with a short reason."""
    target_apps = [t.app for t in (action.target, action.to) if t is not None]
    if _forbidden_app(action.app) or any(_forbidden_app(a) for a in target_apps):
        return RiskLevel.FORBIDDEN, "password manager"
    roles = [t.role.lower() for t in (action.target, action.to) if t is not None and t.role]
    if any(r in FORBIDDEN_ROLES for r in roles):
        return RiskLevel.FORBIDDEN, "secure text field"

    if action.kind in READ_KINDS:
        return RiskLevel.READ, "does not change anything"

    if action.kind == ActionKind.KEY and frozenset(action.keys) in SENSITIVE_CHORDS:
        return RiskLevel.SENSITIVE, "key chord that commits or deletes"

    text = _target_text(action)
    for word in SENSITIVE_WORDS:
        if word in text:
            return RiskLevel.SENSITIVE, f"target mentions '{word}'"

    return RiskLevel.REVERSIBLE, "reversible input"


class Judge(Protocol):
    """A model that rates an action. It can only raise the risk level."""

    def rate(self, action: Action, context: str) -> RiskLevel: ...


@dataclass(frozen=True)
class Decision:
    risk: RiskLevel
    reason: str

    @property
    def allowed(self) -> bool:
        return self.risk < RiskLevel.FORBIDDEN

    @property
    def needs_confirmation(self) -> bool:
        return self.risk == RiskLevel.SENSITIVE


class PolicyEngine:
    def __init__(self, judge: Judge | None = None) -> None:
        self._judge = judge

    def decide(self, action: Action, context: str = "", after_untrusted: bool = False) -> Decision:
        """Decide how to treat an action.

        ``after_untrusted`` is set when the plan was formed after reading
        third-party content (web pages, emails). It never lowers a level.
        """
        risk, reason = classify(action)
        if risk == RiskLevel.FORBIDDEN:
            return Decision(risk, reason)
        if self._judge is not None:
            rated = self._judge.rate(action, context)
            if rated > risk:
                risk, reason = rated, "judge model raised the level"
        if after_untrusted and risk == RiskLevel.REVERSIBLE and action.kind == ActionKind.TYPE:
            # Typing text that came from a page into another place is how
            # injected instructions leak data; ask first.
            risk, reason = RiskLevel.SENSITIVE, "typing after reading untrusted content"
        return Decision(risk, reason)
