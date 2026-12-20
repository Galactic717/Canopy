"""Grounding and latency benchmark for candidate "hands" models.

Sends each screenshot and instruction to a local OpenAI-compatible server
(Ollama, llama.cpp server, MLX-LM server or vLLM) and checks whether the
returned click point falls inside the target box. Standard library only, so it
runs on a fresh Mac with nothing but Python.

Dataset: a JSONL file, one sample per line:
    {"image": "shots/settings.png", "instruction": "Click Wi-Fi",
     "bbox": [x0, y0, x1, y1]}
bbox is in the image's own pixels; image paths are relative to the JSONL file.

Example:
    python3 grounding.py samples.jsonl --model hf.co/prithivMLmods/Holo-3.1-9B-GGUF \\
        --base-url http://localhost:11434/v1 --coords norm1000 --out results.json
"""

from __future__ import annotations

import argparse
import base64
import json
import platform
import re
import statistics
import struct
import sys
import time
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

PROMPT = (
    "You control a computer. Look at the screenshot and answer with the single point "
    'to click for this instruction, as JSON {{"x": <number>, "y": <number>}} and '
    "nothing else.\nInstruction: {instruction}"
)

COORD_MODES = ("pixel", "norm1", "norm1000")

_JSON_POINT = re.compile(r'"x"\s*:\s*(-?\d+(?:\.\d+)?)\s*,\s*"y"\s*:\s*(-?\d+(?:\.\d+)?)')
_PAIR = re.compile(r"\(?\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\)?")


@dataclass
class Sample:
    image: Path
    instruction: str
    bbox: tuple[float, float, float, float]


@dataclass
class Result:
    image: str
    instruction: str
    point: tuple[float, float] | None
    hit: bool
    seconds: float
    replied: bool
    error: str | None = None


def load_samples(path: Path) -> list[Sample]:
    samples = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        bbox = tuple(float(v) for v in row["bbox"])
        if len(bbox) != 4:
            raise ValueError(f"line {n}: bbox needs 4 numbers")
        samples.append(Sample(path.parent / row["image"], row["instruction"], bbox))
    return samples


def png_size(data: bytes) -> tuple[int, int]:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("only PNG screenshots are supported")
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def parse_point(text: str) -> tuple[float, float] | None:
    """Find the click point in a model reply: JSON first, then the first (x, y) pair."""
    match = _JSON_POINT.search(text) or _PAIR.search(text)
    if not match:
        return None
    return float(match.group(1)), float(match.group(2))


def to_pixels(point: tuple[float, float], mode: str, size: tuple[int, int]) -> tuple[float, float]:
    x, y = point
    w, h = size
    if mode == "norm1":
        return x * w, y * h
    if mode == "norm1000":
        return x * w / 1000, y * h / 1000
    return x, y


def is_hit(point: tuple[float, float], bbox: tuple[float, float, float, float]) -> bool:
    x, y = point
    x0, y0, x1, y1 = bbox
    return x0 <= x <= x1 and y0 <= y <= y1


def ask(base_url: str, model: str, image: bytes, instruction: str, timeout: float) -> str:
    body = {
        "model": model,
        "temperature": 0,
        "reasoning_effort": "none",  # no thinking out loud, as in the core
        "max_tokens": 64,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/png;base64," + base64.b64encode(image).decode()
                        },
                    },
                    {"type": "text", "text": PROMPT.format(instruction=instruction)},
                ],
            }
        ],
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        reply = json.load(response)
    return reply["choices"][0]["message"]["content"] or ""


def run_sample(sample: Sample, args: argparse.Namespace) -> Result:
    data = sample.image.read_bytes()
    size = png_size(data)
    start = time.perf_counter()
    try:
        text = ask(args.base_url, args.model, data, sample.instruction, args.timeout)
    except Exception as exc:  # network errors, server errors, bad JSON
        return Result(
            str(sample.image),
            sample.instruction,
            None,
            False,
            time.perf_counter() - start,
            False,
            repr(exc),
        )
    seconds = time.perf_counter() - start
    raw = parse_point(text)
    point = to_pixels(raw, args.coords, size) if raw else None
    hit = point is not None and is_hit(point, sample.bbox)
    return Result(
        str(sample.image),
        sample.instruction,
        point,
        hit,
        seconds,
        True,
        None if raw else f"no point in reply: {text[:80]!r}",
    )


def summarize(results: list[Result]) -> dict:
    times = sorted(r.seconds for r in results if r.replied)
    ok = [r for r in results if r.hit]
    p90 = times[max(0, round(0.9 * len(times)) - 1)] if times else None
    return {
        "samples": len(results),
        "accuracy": round(len(ok) / len(results), 3) if results else None,
        "p50_seconds": round(statistics.median(times), 3) if times else None,
        "p90_seconds": round(p90, 3) if p90 is not None else None,
        "errors": sum(1 for r in results if r.point is None),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", default="http://localhost:11434/v1")
    parser.add_argument(
        "--coords",
        choices=COORD_MODES,
        default="pixel",
        help="how the model reports points (check its model card)",
    )
    parser.add_argument("--profile", default="", help="hardware profile label for the report")
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument(
        "--warmup", type=int, default=1, help="samples to run first and leave out of the numbers"
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    samples = load_samples(args.dataset)
    for sample in samples[: args.warmup]:
        run_sample(sample, args)
    results = []
    for n, sample in enumerate(samples, 1):
        result = run_sample(sample, args)
        results.append(result)
        mark = "hit " if result.hit else "miss"
        print(
            f"[{n}/{len(samples)}] {mark} {result.seconds:5.2f}s  {sample.instruction}",
            file=sys.stderr,
        )

    report = {
        "model": args.model,
        "coords": args.coords,
        "profile": args.profile,
        "machine": {"system": platform.system(), "arch": platform.machine()},
        "summary": summarize(results),
        "results": [asdict(r) for r in results],
    }
    print(json.dumps(report["summary"], indent=2))
    if args.out:
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
