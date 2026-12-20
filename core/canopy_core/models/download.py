"""Fetch model files from the Hugging Face Hub and check every byte.

Each file is checked against the hash the Hub lists for it: SHA-256 for files
stored with Git LFS, and the git blob hash (SHA-1 over "blob <size>\\0" and the
content) for small files. Files go to a temporary name first and are moved into
place only after the check, so a broken download never looks complete.

Standard library only.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from canopy_core.models.router import ModelEntry

HUB = "https://huggingface.co"
CHUNK = 1 << 20


class DownloadError(Exception):
    pass


@dataclass(frozen=True)
class RemoteFile:
    path: str
    size: int
    sha256: str | None  # LFS files
    git_sha1: str | None  # small files


def _get_json(url: str, timeout: float = 60) -> object:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.load(response)


def list_files(repo: str, revision: str, hub: str = HUB) -> list[RemoteFile]:
    url = f"{hub}/api/models/{repo}/tree/{urllib.parse.quote(revision)}?recursive=true"
    items = _get_json(url)
    if not isinstance(items, list):
        raise DownloadError(f"unexpected listing for {repo}")
    files = []
    for item in items:
        if item.get("type") != "file":
            continue
        lfs = item.get("lfs") or {}
        files.append(
            RemoteFile(
                path=item["path"],
                size=int(lfs.get("size", item.get("size", 0))),
                sha256=lfs.get("oid") or lfs.get("sha256"),
                git_sha1=None if lfs else item.get("oid"),
            )
        )
    return files


def wanted(files: list[RemoteFile], patterns: tuple[str, ...]) -> list[RemoteFile]:
    def match(path: str) -> bool:
        for p in patterns:
            if p.endswith("/**") and path.startswith(p[:-2]):
                return True
            if fnmatch.fnmatchcase(path, p):
                return True
        return False

    return [f for f in files if match(f.path)]


def _safe_target(root: Path, rel: str) -> Path:
    target = (root / rel).resolve()
    if root.resolve() not in target.parents:
        raise DownloadError(f"refusing a path outside the model folder: {rel}")
    return target


def verify(path: Path, expected: RemoteFile) -> bool:
    if not path.exists() or path.stat().st_size != expected.size:
        return False
    if expected.sha256:
        h = hashlib.sha256()
    elif expected.git_sha1:
        h = hashlib.sha1(f"blob {expected.size}\0".encode())
    else:
        return False
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest() == (expected.sha256 or expected.git_sha1)


def model_dir(root: Path, entry: ModelEntry) -> Path:
    return root / entry.id


def is_complete(root: Path, entry: ModelEntry) -> bool:
    marker = model_dir(root, entry) / ".complete"
    return marker.exists()


def download(
    entry: ModelEntry,
    root: Path,
    hub: str = HUB,
    progress: Callable[[str, int, int], None] | None = None,
    allow_unpinned: bool | None = None,
) -> Path:
    """Download the entry's files into root/<id>/ and return that folder."""
    if not entry.files:
        raise DownloadError(f"{entry.id} is served by a model runtime, not downloaded here")
    if allow_unpinned is None:
        allow_unpinned = os.environ.get("CANOPY_DEV") == "1"
    if entry.revision is None and not allow_unpinned:
        raise DownloadError(
            f"{entry.id} has no pinned revision; set CANOPY_DEV=1 to use the newest commit"
        )
    revision = entry.revision or "main"
    folder = model_dir(root, entry)
    folder.mkdir(parents=True, exist_ok=True)
    remote = wanted(list_files(entry.repo, revision, hub), entry.files)
    if not remote:
        raise DownloadError(f"none of {entry.files} found in {entry.repo}")
    total = sum(f.size for f in remote)
    done = 0
    for f in remote:
        target = _safe_target(folder, f.path)
        if verify(target, f):
            done += f.size
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")
        rev, rel = urllib.parse.quote(revision), urllib.parse.quote(f.path)
        url = f"{hub}/{entry.repo}/resolve/{rev}/{rel}"
        with urllib.request.urlopen(url, timeout=120) as response, tmp.open("wb") as out:
            while chunk := response.read(CHUNK):
                out.write(chunk)
                done += len(chunk)
                if progress:
                    progress(entry.id, done, total)
        if not verify(tmp, f):
            tmp.unlink(missing_ok=True)
            raise DownloadError(f"{entry.id}: {f.path} does not match the hash the Hub lists")
        tmp.replace(target)
    (folder / ".complete").write_text(revision, encoding="utf-8")
    return folder
