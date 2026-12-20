"""Prepare what the Windows installer ships besides the app itself.

    python scripts/stage_bundle.py [--uv PATH] [--target TRIPLE] [--pin]

Writes, inside apps/desktop/src-tauri (both folders are ignored by git):

* bundle/core/    the core's tracked source files, pyproject.toml and uv.lock
* bundle/models/  models/manifest.json, with --pin every downloadable entry
                  pinned to the Hub commit it points at today
* bundle/THIRD_PARTY_LICENSES.txt  license texts of everything compiled
                  into the app or shipped next to it: Rust crates, the UI's
                  JavaScript packages and uv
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
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", folder],
        cwd=ROOT,
        capture_output=True,
        check=True,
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


LICENSE_NAMES = ("LICENSE", "LICENCE", "COPYING", "NOTICE", "UNLICENSE")


def license_texts(folder: Path) -> list[tuple[str, str]]:
    """License and notice files at the top of a package folder."""
    out = []
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        if path.is_file() and path.name.upper().startswith(LICENSE_NAMES):
            out.append((path.name, path.read_text(encoding="utf-8", errors="replace")))
    return out


def rust_packages(triple: str) -> list[tuple[str, str, str, Path]]:
    """Crates linked into the app for the target: name, version, license, folder."""
    tauri = TAURI / "Cargo.toml"
    meta = json.loads(
        subprocess.run(
            [
                "cargo",
                "metadata",
                "--format-version",
                "1",
                "--locked",
                "--manifest-path",
                str(tauri),
                "--filter-platform",
                triple,
            ],
            capture_output=True,
            check=True,
        ).stdout
    )
    packages = {p["id"]: p for p in meta["packages"]}
    nodes = {n["id"]: n for n in meta["resolve"]["nodes"]}
    root = meta["resolve"]["root"]
    seen, todo = set(), [root]
    while todo:  # follow normal dependencies only: build and dev tools are not shipped
        current = todo.pop()
        if current in seen:
            continue
        seen.add(current)
        for dep in nodes[current]["deps"]:
            if any(k["kind"] is None for k in dep["dep_kinds"]):
                todo.append(dep["pkg"])
    seen.discard(root)
    out = []
    for pid in seen:
        p = packages[pid]
        out.append(
            (
                p["name"],
                p["version"],
                p.get("license") or "see files",
                Path(p["manifest_path"]).parent,
            )
        )
    return sorted(out)


def js_packages() -> list[tuple[str, str, str, Path]]:
    """Packages bundled into the UI's JavaScript."""
    desktop = ROOT / "apps" / "desktop"
    try:
        raw = subprocess.run(
            ["pnpm", "licenses", "list", "--prod", "--json"],
            cwd=desktop,
            capture_output=True,
            check=True,
            text=True,
            shell=sys.platform == "win32",
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"pnpm licenses list failed: {exc}") from exc
    out = []
    for license_id, items in json.loads(raw).items():
        for item in items:
            for version, path in zip(item.get("versions", []), item.get("paths", []), strict=False):
                out.append((item["name"], version, license_id, Path(path)))
    return sorted(out)


def stage_licenses(dest: Path, triple: str) -> int:
    sections = [
        "Third-party software in Canopy\n"
        "==============================\n\n"
        "Canopy itself is Apache-2.0 (see LICENSE and NOTICE). The app links or\n"
        "ships the software below; each keeps its own license, reproduced here.\n"
        "Python packages are not shipped: the app installs them from PyPI on\n"
        "first start, exactly as core/uv.lock lists them. Models are not shipped\n"
        "either; NOTICE lists the ones the app can download and their licenses.\n"
        "Crates under MPL-2.0 are used unmodified; their source is on crates.io.\n"
    ]
    groups = [
        (
            "uv (ships next to Canopy.exe)",
            [("uv", "", "MIT OR Apache-2.0", ROOT / "third_party" / "uv")],
        ),  # noqa: E501
        ("Rust crates compiled into Canopy.exe", rust_packages(triple)),
        ("JavaScript packages bundled into the window", js_packages()),
    ]
    count = 0
    for title, packages in groups:
        sections.append(f"\n\n{'#' * 72}\n# {title}\n{'#' * 72}\n")
        for name, version, license_id, folder in packages:
            texts = license_texts(folder)
            sections.append(f"\n{'-' * 72}\n{name} {version}  ({license_id})\n{'-' * 72}\n")
            if not texts:
                sections.append("No license file in the package; its license is named above.\n")
            for file_name, text in texts:
                sections.append(f"\n[{file_name}]\n{text.strip()}\n")
            count += 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("".join(sections), encoding="utf-8")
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
    packages = stage_licenses(bundle / "THIRD_PARTY_LICENSES.txt", triple)

    binaries = TAURI / "binaries"
    binaries.mkdir(exist_ok=True)
    suffix = ".exe" if "windows" in triple else ""
    target = binaries / f"uv-{triple}{suffix}"
    shutil.copy2(uv, target)
    print(f"staged {files} core files, the manifest, {packages} licenses and {target.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
