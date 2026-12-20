"""Prepare what the Windows installer ships besides the app itself.

    python scripts/stage_bundle.py [--uv PATH] [--target TRIPLE] [--pin]

Writes, inside apps/desktop/src-tauri (both folders are ignored by git):

* bundle/core/    the core's tracked source files, pyproject.toml and uv.lock
* bundle/models/  models/manifest.json, with --pin every downloadable entry
                  pinned to the Hub commit it points at today
* binaries/uv-<target triple>[.exe]  the uv that starts the core

Then build with:

    pnpm --dir apps/desktop tauri build --config src-tauri/tauri.bundle.conf.json

Standard library only.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAURI = ROOT / "apps" / "desktop" / "src-tauri"
HUB = "https://huggingface.co"


def tracked(folder: str) -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", folder], cwd=ROOT, capture_output=True, check=True
    ).stdout.decode()
    return [Path(p) for p in out.split("\0") if p]


def host_triple() -> str:
    out = subprocess.run(["rustc", "-vV"], capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        if line.startswith("host:"):
            return line.split()[1]
    raise SystemExit("could not read the host target triple from rustc -vV")


def hub_commit(repo: str) -> str:
    url = f"{HUB}/api/models/{repo}/revision/main"
    with urllib.request.urlopen(url, timeout=60) as response:
        sha = json.load(response).get("sha")
    if not isinstance(sha, str) or len(sha) != 40:
        raise SystemExit(f"no commit for {repo}")
    return sha


def stage_core(dest: Path) -> int:
    count = 0
    for rel in tracked("core"):
        if rel.parts[1] == "tests":
            continue  # tests stay in the repository
        target = dest / Path(*rel.parts[1:])
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, target)
        count += 1
    for needed in ("pyproject.toml", "uv.lock", "README.md"):
        if not (dest / needed).is_file():
            raise SystemExit(f"core/{needed} is missing or not tracked by git")
    return count


def stage_manifest(dest: Path, pin: bool) -> None:
    manifest = json.loads((ROOT / "models" / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["models"]:
        if not entry.get("files") or entry.get("revision"):
            continue
        if not pin:
            print(f"warning: {entry['id']} is not pinned; downloads need CANOPY_DEV=1")
            continue
        repo = entry["source"].removeprefix("hf:")
        entry["revision"] = hub_commit(urllib.parse.quote(repo, safe="/"))
        print(f"pinned {entry['id']} to {entry['revision']}")
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--uv", help="path to the uv binary to ship (default: uv on PATH)")
    parser.add_argument("--target", help="Rust target triple (default: rustc's host)")
    parser.add_argument("--pin", action="store_true", help="pin model revisions from the Hub")
    args = parser.parse_args(argv)

    uv = Path(args.uv or shutil.which("uv") or "")
    if not uv.is_file():
        raise SystemExit("uv not found; pass --uv PATH")
    triple = args.target or host_triple()

    bundle = TAURI / "bundle"
    shutil.rmtree(bundle, ignore_errors=True)
    files = stage_core(bundle / "core")
    stage_manifest(bundle / "models", args.pin)

    binaries = TAURI / "binaries"
    binaries.mkdir(exist_ok=True)
    suffix = ".exe" if "windows" in triple else ""
    target = binaries / f"uv-{triple}{suffix}"
    shutil.copy2(uv, target)
    print(f"staged {files} core files, the manifest and {target.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
