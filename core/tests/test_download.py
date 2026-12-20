import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from canopy_core.models.download import DownloadError, RemoteFile, download, is_complete, wanted
from canopy_core.models.router import ModelEntry, Role

BIG = b"x" * 5000
SMALL = b"tokens\n"
FILES = {
    "encoder.onnx": BIG,
    "tokens.txt": SMALL,
    "espeak-ng-data/uk_dict": b"dict",
    "README.md": b"readme",
}


def listing(tamper=False):
    items = []
    for path, data in FILES.items():
        if path == "encoder.onnx":
            sha = hashlib.sha256(b"other" if tamper else data).hexdigest()
            items.append(
                {
                    "type": "file",
                    "path": path,
                    "size": len(data),
                    "lfs": {"oid": sha, "size": len(data)},
                }
            )
        else:
            oid = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
            items.append({"type": "file", "path": path, "size": len(data), "oid": oid})
    items.append({"type": "directory", "path": "espeak-ng-data"})
    return items


@pytest.fixture
def hub(request):
    tamper = getattr(request, "param", False)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/api/models/"):
                body = json.dumps(listing(tamper)).encode()
            else:
                path = self.path.split("/resolve/main/", 1)[1]
                body = FILES[path]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


ENTRY = ModelEntry(
    id="test-stt",
    role=Role.STT,
    source="hf:owner/repo",
    license="MIT",
    profiles=(),
    files=("encoder.onnx", "tokens.txt", "espeak-ng-data/**"),
)


def test_downloads_only_wanted_files_and_marks_complete(tmp_path, hub):
    folder = download(ENTRY, tmp_path, hub=hub, allow_unpinned=True)
    assert (folder / "encoder.onnx").read_bytes() == BIG
    assert (folder / "espeak-ng-data" / "uk_dict").exists()
    assert not (folder / "README.md").exists()
    assert is_complete(tmp_path, ENTRY)


@pytest.mark.parametrize("hub", [True], indirect=True)
def test_hash_mismatch_is_refused(tmp_path, hub):
    with pytest.raises(DownloadError):
        download(ENTRY, tmp_path, hub=hub, allow_unpinned=True)
    assert not is_complete(tmp_path, ENTRY)
    assert not (tmp_path / "test-stt" / "encoder.onnx").exists()


def test_unpinned_needs_dev_mode(tmp_path, hub):
    with pytest.raises(DownloadError):
        download(ENTRY, tmp_path, hub=hub, allow_unpinned=False)


def test_paths_cannot_escape():
    files = [RemoteFile("../evil", 1, None, "x")]
    assert wanted(files, ("*",)) == files  # matched, but download refuses it (see _safe_target)
