"""Where Canopy keeps its data on each platform."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def data_dir() -> Path:
    if "CANOPY_DATA_DIR" in os.environ:
        return Path(os.environ["CANOPY_DATA_DIR"])
    if sys.platform == "win32" and "APPDATA" in os.environ:
        return Path(os.environ["APPDATA"]) / "Canopy"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Canopy"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "canopy"


def models_dir() -> Path:
    return data_dir() / "models"
