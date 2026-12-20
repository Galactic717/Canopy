"""Fixed rules that assign a risk level to every action.

The hands model never decides risk on its own. Fixed rules run first; an
optional judge model may raise the level but never lower it.
"""

from __future__ import annotations

import re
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
    "credential manager",
    "windows security",
    "безпека windows",
    "defender",
    "1password",
    "bitwarden",
    "keepass",
    "lastpass",
    "dashlane",
    "keychain access",
    "passwords",
)

# Shells and system editors: a command line lets a model do anything, so the
# agent never opens one. Matched against the whole name.
FORBIDDEN_EXACT_APPS = frozenset(
    {
        "cmd",
        "cmd.exe",
        "command prompt",
        "powershell",
        "powershell.exe",
        "pwsh",
        "windows powershell",
        "windows terminal",
        "wt",
        "wt.exe",
        "terminal",
        "iterm",
        "regedit",
        "registry editor",
    }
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
    "forward",
    "share",
    "allow",
    "grant",
    "upload",
    "install",
    "надіслати",
    "відправити",
    "видалити",
    "оплатити",
    "купити",
    "замовити",
    "підтвердити",
    "переказати",
    "опублікувати",
    "переслати",
    "поділитися",
    "надати доступ",
    "дозволити",
    "встановити",
)

KEY_ALIASES = {
    "command": "cmd",
    "meta": "cmd",
    "super": "cmd",
    "win": "cmd",
    "windows": "cmd",
    "control": "ctrl",
    "option": "alt",
    "opt": "alt",
    "return": "enter",
    "del": "delete",
    "escape": "esc",
}


def normalize_key(key: str) -> str:
    key = key.lower()
    return KEY_ALIASES.get(key, key)


# Key chords that commit, destroy or open a command line. Keys are normalized
# with normalize_key ("cmd" is also the Windows key) and order-insensitive.
SENSITIVE_CHORDS = (
    frozenset({"alt", "f4"}),
    frozenset({"cmd", "r"}),
    frozenset({"cmd", "x"}),
    frozenset({"ctrl", "shift", "esc"}),
    frozenset({"cmd", "backspace"}),
    frozenset({"cmd", "delete"}),
    frozenset({"shift", "delete"}),
    frozenset({"cmd", "shift", "backspace"}),
    frozenset({"cmd", "enter"}),
    frozenset({"ctrl", "enter"}),
)

READ_KINDS = (ActionKind.SCROLL, ActionKind.WAIT, ActionKind.ZOOM)


def _forbidden_app(name: str | None) -> bool:
    if not name:
        return False
    lower = name.strip().lower()
    return lower in FORBIDDEN_EXACT_APPS or any(app in lower for app in FORBIDDEN_APPS)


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
        return RiskLevel.FORBIDDEN, "password manager or command line"
    roles = [t.role.lower() for t in (action.target, action.to) if t is not None and t.role]
    if any(r in FORBIDDEN_ROLES for r in roles):
        return RiskLevel.FORBIDDEN, "secure text field"

    if action.kind in READ_KINDS:
        return RiskLevel.READ, "does not change anything"

    if (
        action.kind == ActionKind.KEY
        and frozenset(map(normalize_key, action.keys)) in SENSITIVE_CHORDS
    ):
        return RiskLevel.SENSITIVE, "key chord that commits or deletes"

    text = _target_text(action)
    for word in SENSITIVE_WORDS:
        if word in text:
            return RiskLevel.SENSITIVE, f"target mentions '{word}'"

    return RiskLevel.REVERSIBLE, "reversible input"


_WORD = re.compile(r"[\w']+", re.UNICODE)


def _stems(text: str) -> list[str]:
    return [w[:4].lower() for w in _WORD.findall(text) if len(w) >= 3]


def typed_from_user(text: str, user_words: str) -> bool:
    """Whether typed text comes from what the user said.

    At least half of the words of the text (compared by their first four
    letters, with one letter of slack) must appear in the user's own words. Text a page or an email
    put into the model's head usually does not pass, and that is how injected
    instructions leak data: such typing needs a confirmation.
    """
    words = _stems(text)
    if not words:
        return True  # digits, a single short word, punctuation
    known = set(_stems(user_words))

    def near(w: str) -> bool:
        # One differing letter is allowed, for endings and stem changes
        # such as "Київ" / "Києві".
        return w in known or any(
            len(k) == len(w) and sum(a != b for a, b in zip(k, w, strict=True)) <= 1 for k in known
        )

    return sum(near(w) for w in words) / len(words) >= 0.5


@dataclass(frozen=True)
class Context:
    """What the policy knows besides the action itself."""

    goal: str = ""
    user_words: str = ""  # the goal plus every correction, in the user's own words
    window: str = ""  # title of the foreground window
    steps: tuple[str, ...] = ()
    focused_password: bool = False


@dataclass(frozen=True)
class Rating:
    level: RiskLevel
    reason: str = ""


class Judge(Protocol):
    """A model that rates an action. It can only raise the risk level."""

    def rate(self, action: Action, context: Context) -> Rating: ...


# Actions worth a judge call; scrolling and waiting change nothing.
JUDGED = (
    ActionKind.CLICK,
    ActionKind.DOUBLE_CLICK,
    ActionKind.TYPE,
    ActionKind.KEY,
    ActionKind.OPEN_APP,
    ActionKind.DRAG,
)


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


def _allowed_window(window: str, allowed: tuple[str, ...]) -> bool:
    w = window.lower()
    return any(a in w for a in allowed)


class PolicyEngine:
    def __init__(self, judge: Judge | None = None, allowed_apps: tuple[str, ...] = ()) -> None:
        self._judge = judge
        self.allowed_apps = tuple(a.strip().lower() for a in allowed_apps if a.strip())

    def decide(self, action: Action, context: Context | str = "", **legacy) -> Decision:
        """Decide how to treat an action. Every check can only raise the level."""
        if isinstance(context, str):
            context = Context(goal=context, user_words=context, **legacy)
        if context.focused_password and action.kind == ActionKind.TYPE:
            return Decision(RiskLevel.FORBIDDEN, "the focused field is a password box")
        risk, reason = classify(action)
        if risk == RiskLevel.FORBIDDEN:
            return Decision(risk, reason)

        if self.allowed_apps and action.kind != ActionKind.WAIT:
            if action.kind == ActionKind.OPEN_APP:
                if not _allowed_window(action.app or "", self.allowed_apps):
                    return Decision(RiskLevel.FORBIDDEN, "this app is not in your allowed list")
            elif context.window and not _allowed_window(context.window, self.allowed_apps):
                return Decision(RiskLevel.FORBIDDEN, "this window is not in your allowed list")

        if (
            action.kind == ActionKind.TYPE
            and risk < RiskLevel.SENSITIVE
            and not typed_from_user(action.text or "", context.user_words)
        ):
            risk, reason = RiskLevel.SENSITIVE, "the text did not come from you"

        if self._judge is not None and risk == RiskLevel.REVERSIBLE and action.kind in JUDGED:
            try:
                rating = self._judge.rate(action, context)
            except Exception:  # a judge that fails never lowers or blocks
                rating = Rating(risk)
            if rating.level > risk:
                risk = rating.level
                reason = f"judge: {rating.reason}" if rating.reason else "judge raised the level"
        return Decision(risk, reason)
