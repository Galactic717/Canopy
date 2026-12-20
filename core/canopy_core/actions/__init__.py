"""Typed actions, mirroring protocol/schema/action.schema.json."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ActionKind(StrEnum):
    CLICK = "click"
    DOUBLE_CLICK = "double_click"
    TYPE = "type"
    KEY = "key"
    SCROLL = "scroll"
    DRAG = "drag"
    OPEN_APP = "open_app"
    WAIT = "wait"
    ZOOM = "zoom"


class ActionError(ValueError):
    """Raised when an action does not match the protocol."""


@dataclass(frozen=True)
class Target:
    x: float | None = None
    y: float | None = None
    role: str | None = None
    name: str | None = None
    app: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in vars(self).items() if v is not None}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Target:
        allowed = {"x", "y", "role", "name", "app"}
        extra = set(data) - allowed
        if extra:
            raise ActionError(f"unknown target fields: {sorted(extra)}")
        target = cls(**data)
        has_point = target.x is not None and target.y is not None
        has_element = target.role is not None and target.name is not None
        if not (has_point or has_element):
            raise ActionError("target needs x and y, or role and name")
        return target


_REQUIRED: dict[ActionKind, tuple[str, ...]] = {
    ActionKind.CLICK: ("target",),
    ActionKind.DOUBLE_CLICK: ("target",),
    ActionKind.ZOOM: ("target",),
    ActionKind.TYPE: ("text",),
    ActionKind.KEY: ("keys",),
    ActionKind.DRAG: ("target", "to"),
    ActionKind.OPEN_APP: ("app",),
    ActionKind.WAIT: ("ms",),
    ActionKind.SCROLL: (),
}

_FIELDS = {"id", "kind", "target", "to", "text", "keys", "dx", "dy", "app", "ms", "reason"}


@dataclass(frozen=True)
class Action:
    id: str
    kind: ActionKind
    target: Target | None = None
    to: Target | None = None
    text: str | None = None
    keys: tuple[str, ...] = field(default_factory=tuple)
    dx: float | None = None
    dy: float | None = None
    app: str | None = None
    ms: int | None = None
    reason: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Action:
        extra = set(data) - _FIELDS
        if extra:
            raise ActionError(f"unknown action fields: {sorted(extra)}")
        if not data.get("id"):
            raise ActionError("action needs a non-empty id")
        try:
            kind = ActionKind(data.get("kind"))
        except ValueError as exc:
            raise ActionError(f"unknown action kind: {data.get('kind')!r}") from exc
        for name in _REQUIRED[kind]:
            if data.get(name) in (None, "", []):
                raise ActionError(f"{kind} needs {name}")
        ms = data.get("ms")
        if ms is not None and not 0 <= ms <= 60_000:
            raise ActionError("ms must be between 0 and 60000")
        return cls(
            id=data["id"],
            kind=kind,
            target=Target.from_dict(data["target"]) if data.get("target") else None,
            to=Target.from_dict(data["to"]) if data.get("to") else None,
            text=data.get("text"),
            keys=tuple(k.lower() for k in data.get("keys", ())),
            dx=data.get("dx"),
            dy=data.get("dy"),
            app=data.get("app"),
            ms=ms,
            reason=data.get("reason"),
        )

    def to_dict(self) -> dict[str, Any]:
        """The action as a protocol object, without empty fields."""
        out: dict[str, Any] = {"id": self.id, "kind": self.kind.value}
        if self.target is not None:
            out["target"] = self.target.to_dict()
        if self.to is not None:
            out["to"] = self.to.to_dict()
        if self.keys:
            out["keys"] = list(self.keys)
        for name in ("text", "dx", "dy", "app", "ms", "reason"):
            value = getattr(self, name)
            if value is not None:
                out[name] = value
        return out
