"""Pipecat processors of the voice loop. Skipped unless the voice extra is installed."""

import asyncio

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pipecat")
pytest.importorskip("pyaudio")

from pipecat.frames.frames import (  # noqa: E402
    InputAudioRawFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.tests.utils import run_test  # noqa: E402

from canopy_core.voice.pipeline import (  # noqa: E402
    Bridge,
    MicGate,
    SherpaSTTService,
    SherpaTTSService,
)


class Collector:
    def __init__(self):
        self.calls = []

    def speech_started(self):
        self.calls.append("start")

    def speech_stopped(self):
        self.calls.append("stop")

    def transcript(self, text):
        self.calls.append(text)


def audio():
    return InputAudioRawFrame(audio=b"\0\0" * 160, sample_rate=16000, num_channels=1)


def test_bridge_keeps_transcripts_away_from_tts():
    collector = Collector()
    down, _ = asyncio.run(
        run_test(
            Bridge(collector),
            frames_to_send=[
                UserStartedSpeakingFrame(),
                TranscriptionFrame("привіт", "user", "now"),
                UserStoppedSpeakingFrame(),
            ],
        )
    )
    assert not any(isinstance(f, TranscriptionFrame) for f in down)
    # System frames (start/stop) can overtake the transcript, which is why the
    # collector waits a moment after the stop before it hands the turn over.
    assert sorted(collector.calls) == sorted(["start", "привіт", "stop"])
    assert collector.calls[0] == "start"


def test_push_to_talk_gate():
    gate = MicGate("ptt")
    down, _ = asyncio.run(run_test(gate, frames_to_send=[audio()]))
    assert not any(isinstance(f, InputAudioRawFrame) for f in down)
    gate = MicGate("ptt")
    gate.held = True
    down, _ = asyncio.run(run_test(gate, frames_to_send=[audio()]))
    assert any(isinstance(f, InputAudioRawFrame) for f in down)


class FakeTranscriber:
    def transcribe(self, samples):
        assert samples.dtype == np.float32
        return "відкрий edge"


class FakeVoice:
    sample_rate = 16000

    def synthesize(self, text):
        return np.zeros(1600, dtype=np.float32)


class FakeSpeaker:
    def voice_for(self, text):
        return FakeVoice()


def test_stt_service_yields_a_transcript():
    async def go():
        service = SherpaSTTService(FakeTranscriber())
        return [f async for f in service.run_stt(b"\0\0" * 1600)]

    frames = asyncio.run(go())
    assert isinstance(frames[0], TranscriptionFrame) and frames[0].text == "відкрий edge"


def test_tts_service_yields_audio():
    async def go():
        service = SherpaTTSService(FakeSpeaker())
        return [f async for f in service.run_tts("Готово", "ctx")]

    frames = asyncio.run(go())
    assert isinstance(frames[0], TTSAudioRawFrame) and len(frames[0].audio) == 3200
