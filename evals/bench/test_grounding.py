import json
import struct
import threading
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer

import grounding


def tiny_png(width, height):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    raw = b"".join(b"\x00" + b"\x00" * width * 3 for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def test_parse_point():
    assert grounding.parse_point('{"x": 12, "y": 34.5}') == (12.0, 34.5)
    assert grounding.parse_point("click(640, 360)") == (640.0, 360.0)
    assert grounding.parse_point("I can't see it") is None


def test_to_pixels():
    assert grounding.to_pixels((0.5, 0.25), "norm1", (200, 100)) == (100, 25)
    assert grounding.to_pixels((500, 500), "norm1000", (200, 100)) == (100, 50)
    assert grounding.to_pixels((7, 8), "pixel", (200, 100)) == (7, 8)


def test_png_size():
    assert grounding.png_size(tiny_png(30, 20)) == (30, 20)


def test_end_to_end_against_a_fake_server(tmp_path):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps({"choices": [{"message": {"content": '{"x": 15, "y": 10}'}}]})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        (tmp_path / "a.png").write_bytes(tiny_png(30, 20))
        rows = [
            {"image": "a.png", "instruction": "hit", "bbox": [10, 5, 20, 15]},
            {"image": "a.png", "instruction": "miss", "bbox": [0, 0, 5, 5]},
        ]
        dataset = tmp_path / "set.jsonl"
        dataset.write_text("\n".join(json.dumps(r) for r in rows))
        out = tmp_path / "out.json"
        grounding.main(
            [
                str(dataset),
                "--model",
                "fake",
                "--warmup",
                "0",
                "--base-url",
                f"http://127.0.0.1:{server.server_port}/v1",
                "--out",
                str(out),
            ]
        )
        summary = json.loads(out.read_text())["summary"]
        assert summary["samples"] == 2
        assert summary["accuracy"] == 0.5
    finally:
        server.shutdown()
