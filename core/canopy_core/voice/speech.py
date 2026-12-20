"""Speech-to-text and text-to-speech on the CPU with sherpa-onnx (Apache-2.0).

Parakeet TDT 0.6B v3 transcribes Ukrainian and English. Piper voices speak.
Piper's own Python package is GPL-3.0, so Canopy runs Piper voice files
through sherpa-onnx instead, which keeps the project Apache-2.0.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import numpy as np

CYRILLIC = re.compile(r"[\u0400-\u04FF]")
THREADS = max(1, min(4, (os.cpu_count() or 2) // 2))


def _sherpa():
    try:
        import sherpa_onnx
    except ModuleNotFoundError as exc:  # the voice extra is not installed
        raise RuntimeError("voice needs the extra: uv sync --extra voice") from exc
    return sherpa_onnx


class Transcriber:
    """Parakeet TDT through sherpa-onnx. Input: 16 kHz mono float32."""

    SAMPLE_RATE = 16000

    def __init__(self, folder: Path) -> None:
        sherpa = _sherpa()
        self._recognizer = sherpa.OfflineRecognizer.from_transducer(
            encoder=str(folder / "encoder.int8.onnx"),
            decoder=str(folder / "decoder.int8.onnx"),
            joiner=str(folder / "joiner.int8.onnx"),
            tokens=str(folder / "tokens.txt"),
            model_type="nemo_transducer",
            num_threads=THREADS,
        )

    def transcribe(self, samples: np.ndarray) -> str:
        if samples.size == 0:
            return ""
        # Very quiet input decodes badly; bring the peak up to a normal level.
        peak = float(np.max(np.abs(samples)))
        if 0 < peak < 0.3:
            samples = samples * (0.5 / peak)
        stream = self._recognizer.create_stream()
        stream.accept_waveform(self.SAMPLE_RATE, samples.astype(np.float32))
        self._recognizer.decode_stream(stream)
        return stream.result.text.strip()


class Voice:
    """One Piper voice through sherpa-onnx."""

    def __init__(self, folder: Path) -> None:
        sherpa = _sherpa()
        onnx = next(p for p in folder.glob("*.onnx"))
        config = sherpa.OfflineTtsConfig(
            model=sherpa.OfflineTtsModelConfig(
                vits=sherpa.OfflineTtsVitsModelConfig(
                    model=str(onnx),
                    tokens=str(folder / "tokens.txt"),
                    data_dir=str(folder / "espeak-ng-data"),
                ),
                num_threads=THREADS,
            ),
        )
        self._tts = sherpa.OfflineTts(config)
        self.sample_rate = self._tts.sample_rate

    def synthesize(self, text: str) -> np.ndarray:
        audio = self._tts.generate(text, sid=0, speed=1.0)
        return np.asarray(audio.samples, dtype=np.float32)


class Speaker:
    """Picks the Ukrainian or the English voice by the script of the text."""

    def __init__(self, uk: Voice, en: Voice | None = None) -> None:
        self.uk = uk
        self.en = en

    def voice_for(self, text: str) -> Voice:
        if self.en is None or CYRILLIC.search(text):
            return self.uk
        return self.en
