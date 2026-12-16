"""Hardware detection and profile choice.

The thresholds are a starting point from comparable projects; stage 0
benchmarks will replace them with measured values.
"""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass
from enum import StrEnum


class Profile(StrEnum):
    SMALL = "small"
    STANDARD = "standard"
    MAX = "max"


@dataclass(frozen=True)
class Hardware:
    ram_gb: float
    apple_silicon: bool
    gpu_vram_gb: float = 0.0


def detect_hardware(gpu_vram_gb: float = 0.0) -> Hardware:
    """Read RAM and CPU type. GPU memory is passed in by the runtime probe."""
    ram_gb = 0.0
    try:
        ram_gb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3
    except (AttributeError, ValueError, OSError):
        pass
    apple_silicon = platform.system() == "Darwin" and platform.machine() == "arm64"
    return Hardware(ram_gb=ram_gb, apple_silicon=apple_silicon, gpu_vram_gb=gpu_vram_gb)


def choose_profile(hw: Hardware) -> Profile:
    # Apple Silicon shares memory between CPU and GPU, so RAM is what counts.
    if hw.apple_silicon:
        if hw.ram_gb >= 32:
            return Profile.MAX
        if hw.ram_gb >= 16:
            return Profile.STANDARD
        return Profile.SMALL
    if hw.gpu_vram_gb >= 24:
        return Profile.MAX
    if hw.gpu_vram_gb >= 12 and hw.ram_gb >= 16:
        return Profile.STANDARD
    return Profile.SMALL
