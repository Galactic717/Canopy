"""The voice loop on Pipecat: microphone → VAD → Parakeet → turn end → agent,
and agent text → Piper → speakers. Runs in its own thread with its own event loop.

Two modes:
- "ptt" (default): the microphone counts only while the push-to-talk key is held.
- "always": the microphone is always on, but muted while Canopy itself speaks,
  because there is no echo cancellation yet and Canopy would hear itself.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncGenerator, Callable
from pathlib import Path

import numpy as np
from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    ErrorFrame,
    Frame,
    InputAudioRawFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.settings import STTSettings, TTSSettings
from pipecat.services.stt_service import SegmentedSTTService
from pipecat.services.tts_service import TTSService
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams
from pipecat.turns.user_turn_processor import UserTurnProcessor
from pipecat.utils.time import time_now_iso8601

from canopy_core.voice.collector import TurnCollector
from canopy_core.voice.speech import Speaker, Transcriber, Voice


class SherpaSTTService(SegmentedSTTService):
    def __init__(self, transcriber: Transcriber, **kwargs) -> None:
        super().__init__(settings=STTSettings(model=None, language=None), **kwargs)
        self._transcriber = transcriber

    @property
    def wants_wav_segments(self) -> bool:
        return False

    @property
    def segment_sample_rate(self) -> int:
        return Transcriber.SAMPLE_RATE

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None, None]:
        samples = np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0
        try:
            text = await asyncio.to_thread(self._transcriber.transcribe, samples)
        except Exception as exc:  # a broken model file should not kill the loop
            yield ErrorFrame(f"speech recognition failed: {exc}")
            return
        if text:
            yield TranscriptionFrame(text, self._user_id, time_now_iso8601())


class SherpaTTSService(TTSService):
    def __init__(self, speaker: Speaker, **kwargs) -> None:
        super().__init__(
            push_start_frame=True,
            push_stop_frames=True,
            settings=TTSSettings(model=None, voice=None, language=None),
            **kwargs,
        )
        self._speaker = speaker

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None, None]:
        voice = self._speaker.voice_for(text)
        try:
            samples = await asyncio.to_thread(voice.synthesize, text)
        except Exception as exc:
            yield ErrorFrame(f"speech synthesis failed: {exc}")
            return
        audio = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
        yield TTSAudioRawFrame(
            audio=audio, sample_rate=voice.sample_rate, num_channels=1, context_id=context_id
        )


class MicGate(FrameProcessor):
    """Drops microphone audio unless Canopy should be listening."""

    def __init__(self, mode: str) -> None:
        super().__init__()
        self.mode = mode
        self.held = False
        self.bot_speaking = False

    def listening(self) -> bool:
        if self.mode == "ptt":
            return self.held
        return not self.bot_speaking

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, BotStartedSpeakingFrame):
            self.bot_speaking = True
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self.bot_speaking = False
        if isinstance(frame, InputAudioRawFrame) and not self.listening():
            return
        await self.push_frame(frame, direction)


class Bridge(FrameProcessor):
    """Hands finished utterances to the agent; keeps transcripts away from TTS."""

    def __init__(self, collector: TurnCollector) -> None:
        super().__init__()
        self._collector = collector

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            self._collector.transcript(frame.text)
            return  # the user's words must not reach the TTS
        if isinstance(frame, UserStartedSpeakingFrame):
            self._collector.speech_started()
        elif isinstance(frame, UserStoppedSpeakingFrame):
            self._collector.speech_stopped()
        await self.push_frame(frame, direction)


class VoiceLoop:
    def __init__(
        self,
        stt_dir: Path,
        uk_voice_dir: Path,
        en_voice_dir: Path | None,
        on_utterance: Callable[[str], None],
        on_speech_start: Callable[[], None],
        mode: str = "ptt",
    ) -> None:
        self._stt_dir = stt_dir
        self._uk = uk_voice_dir
        self._en = en_voice_dir
        self._on_utterance = on_utterance
        self._on_speech_start = on_speech_start
        self.mode = mode
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: PipelineTask | None = None
        self._gate: MicGate | None = None
        self._ready = threading.Event()
        self.error: str | None = None

    def start(self, timeout: float = 120) -> bool:
        threading.Thread(target=self._run, name="canopy-voice", daemon=True).start()
        self._ready.wait(timeout)
        return self._task is not None and self.error is None

    def _run(self) -> None:
        try:
            asyncio.run(self._main())
        except Exception as exc:
            self.error = str(exc)
            logger.exception("voice loop stopped")
            self._ready.set()

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        transcriber = Transcriber(self._stt_dir)
        speaker = Speaker(Voice(self._uk), Voice(self._en) if self._en else None)

        def schedule(delay: float, fn: Callable[[], None]) -> object:
            return self._loop.call_later(delay, fn)

        collector = TurnCollector(
            on_utterance=self._on_utterance,
            on_speech_start=self._on_speech_start,
            schedule=schedule,
            cancel=lambda handle: handle.cancel(),
        )
        transport = LocalAudioTransport(
            LocalAudioTransportParams(audio_in_enabled=True, audio_out_enabled=True)
        )
        self._gate = MicGate(self.mode)
        pipeline = Pipeline(
            [
                transport.input(),
                self._gate,
                VADProcessor(vad_analyzer=SileroVADAnalyzer()),
                SherpaSTTService(transcriber),
                UserTurnProcessor(),
                Bridge(collector),
                SherpaTTSService(speaker),
                transport.output(),
            ]
        )
        self._task = PipelineTask(
            pipeline,
            params=PipelineParams(audio_in_sample_rate=Transcriber.SAMPLE_RATE),
            idle_timeout_secs=None,
            enable_rtvi=False,
        )
        self._ready.set()
        runner = PipelineRunner(handle_sigint=False)
        await runner.add_workers(self._task)
        await runner.run()

    # Called from other threads ---------------------------------------------

    def _call(self, coro_fn: Callable[[], object]) -> None:
        if self._loop is not None and self._task is not None:
            asyncio.run_coroutine_threadsafe(coro_fn(), self._loop)

    def speak(self, text: str) -> None:
        self._call(lambda: self._task.queue_frames([TTSSpeakFrame(text)]))

    def set_held(self, held: bool) -> None:
        if self._loop is not None and self._gate is not None:
            self._loop.call_soon_threadsafe(setattr, self._gate, "held", held)
