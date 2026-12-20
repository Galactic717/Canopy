"""Voice: Pipecat pipeline with Parakeet (speech-to-text) and Piper (text-to-speech).

Importing this package needs nothing extra; the pipeline itself needs the
`voice` extra (`uv sync --extra voice`).
"""

from canopy_core.voice.collector import TurnCollector, classify

__all__ = ["TurnCollector", "classify"]
