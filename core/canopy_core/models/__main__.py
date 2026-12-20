"""python -m canopy_core.models download [--role stt --role tts] [--id ID]"""

from __future__ import annotations

import argparse
import sys

from canopy_core.models import choose_profile, detect_hardware
from canopy_core.models.download import DownloadError, download
from canopy_core.models.router import ModelRouter, Role, load_manifest
from canopy_core.paths import models_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m canopy_core.models")
    sub = parser.add_subparsers(dest="cmd", required=True)
    dl = sub.add_parser("download", help="download speech models")
    dl.add_argument("--role", action="append", choices=["stt", "tts"])
    dl.add_argument("--id", action="append", help="a model id from models/manifest.json")
    args = parser.parse_args(argv)

    router = ModelRouter(load_manifest(), choose_profile(detect_hardware()))
    if args.id:
        entries = [router.get(i) for i in args.id]
    else:
        roles = args.role or ["stt", "tts"]
        entries = [router.pick(Role.STT)]
        if "tts" in roles:
            entries += [router.pick(Role.TTS, "uk"), router.pick(Role.TTS, "en")]
        if "stt" not in roles:
            entries = entries[1:]

    def progress(model_id: str, done: int, total: int) -> None:
        print(f"\r{model_id}: {done / 1e6:.0f} / {total / 1e6:.0f} MB", end="", file=sys.stderr)

    for entry in entries:
        try:
            folder = download(entry, models_dir(), progress=progress)
        except (DownloadError, OSError) as exc:
            print(f"\n{entry.id}: {exc}", file=sys.stderr)
            return 1
        print(f"\n{entry.id}: ready in {folder}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
