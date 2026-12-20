"""Settings the user changes in the app, kept in settings.json in the data folder.

Environment variables still win, so a developer can override anything for one
run. Only known keys with valid values are kept.
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
from pathlib import Path

from canopy_core.paths import data_dir

KEYS = ("base_url", "hands_model", "talker_model", "judge_model", "coords")
MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}$")
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


class SettingsError(ValueError):
    pass


def settings_path() -> Path:
    return data_dir() / "settings.json"


def check_url(url: str) -> str:
    """A model server address. Screenshots go there, so only this computer by default.

    CANOPY_ALLOW_REMOTE_LLM=1 allows another address, for a model server on
    your own network.
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise SettingsError("адреса сервера моделей має починатися з http:// або https://")
    if parts.hostname not in LOOPBACK and os.environ.get("CANOPY_ALLOW_REMOTE_LLM") != "1":
        raise SettingsError(
            "сервер моделей має бути на цьому комп'ютері (localhost); "
            "інша адреса дозволена лише з CANOPY_ALLOW_REMOTE_LLM=1"
        )
    return url.rstrip("/")


def clean(values: dict[str, object]) -> dict[str, str]:
    """Validate a settings update. Raises SettingsError on the first bad value."""
    out: dict[str, str] = {}
    for key, value in values.items():
        if key not in KEYS:
            raise SettingsError(f"невідомий параметр: {key}")
        if not isinstance(value, str):
            raise SettingsError(f"{key} має бути рядком")
        value = value.strip()
        if key == "base_url":
            out[key] = check_url(value)
        elif key == "coords":
            if value not in ("pixel", "norm1", "norm1000"):
                raise SettingsError("coords: pixel, norm1 або norm1000")
            out[key] = value
        else:
            if not MODEL_NAME.match(value):
                raise SettingsError(f"{key}: недопустима назва моделі")
            out[key] = value
    return out


def load(path: Path | None = None) -> dict[str, str]:
    path = path or settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    kept: dict[str, str] = {}
    for key, value in data.items():
        try:
            kept.update(clean({key: value}))
        except SettingsError:
            continue  # a bad or stale line is ignored, never fatal
    return kept


def save(update: dict[str, object], path: Path | None = None) -> dict[str, str]:
    """Merge a validated update into the file and return the whole set."""
    path = path or settings_path()
    merged = load(path) | clean(update)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return merged
