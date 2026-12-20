"""Hardware detection and profile choice.

The thresholds are a starting point from comparable projects; stage 0
benchmarks will replace them with measured values.
"""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
import sys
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


def _ram_bytes() -> int:
    if sys.platform == "win32":

        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(MemoryStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
            return int(status.ullTotalPhys)
        return 0
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, ValueError, OSError):
        return 0


def nvidia_vram_gb() -> float:
    """Memory of the largest NVIDIA GPU, from nvidia-smi; 0 when there is none."""
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return 0.0
    try:
        out = subprocess.run(
            [exe, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return 0.0
    sizes = [float(v) for v in out.split() if v.replace(".", "", 1).isdigit()]
    return max(sizes, default=0.0) / 1024


def detect_hardware(gpu_vram_gb: float | None = None) -> Hardware:
    """Read RAM, CPU type and, when not given, NVIDIA GPU memory."""
    apple_silicon = platform.system() == "Darwin" and platform.machine() == "arm64"
    if gpu_vram_gb is None:
        gpu_vram_gb = 0.0 if apple_silicon else nvidia_vram_gb()
    return Hardware(
        ram_gb=_ram_bytes() / 1024**3, apple_silicon=apple_silicon, gpu_vram_gb=gpu_vram_gb
    )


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
