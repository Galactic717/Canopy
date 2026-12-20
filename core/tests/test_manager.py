import json
from pathlib import Path

from canopy_core.models import Hardware, Profile
from canopy_core.models.download import DownloadError
from canopy_core.models.manager import ModelManager
from canopy_core.models.router import load_manifest
from canopy_core.runtime import RuntimeConfig
from canopy_core.server import Server, Writer


def make(tmp_path, fetch=None, served=None, events=None, on_ready=None):
    events = events if events is not None else []

    def fake_fetch(entry, root, progress=None):
        progress(entry.id, 50, 100)
        progress(entry.id, 100, 100)
        folder = root / entry.id
        folder.mkdir(parents=True)
        (folder / ".complete").write_text("main")
        return folder

    return ModelManager(
        load_manifest(),
        Profile.STANDARD,
        Hardware(ram_gb=32, apple_silicon=False, gpu_vram_gb=12),
        tmp_path,
        events.append,
        spawn=lambda fn: fn(),
        on_ready=on_ready,
        fetch=fetch or fake_fetch,
        served=served
        or (lambda url: ["hf.co/prithivMLmods/Holo-3.1-9B-GGUF:latest", "qwen3.5:2b"]),
    )


def test_snapshot_shows_roles_and_speech(tmp_path):
    snap = make(tmp_path).snapshot(RuntimeConfig())
    assert snap["type"] == "models"
    assert snap["server"]["reachable"] is True
    assert snap["roles"]["hands"] == {
        "selected": "hf.co/prithivMLmods/Holo-3.1-9B-GGUF",
        "recommended": "hf.co/prithivMLmods/Holo-3.1-9B-GGUF",
        "served": True,
    }
    assert snap["roles"]["judge"]["served"] is True
    assert snap["roles"]["talker"]["served"] is False
    stt = next(s for s in snap["speech"] if s["role"] == "stt")
    assert stt["state"] == "missing" and stt["recommended"] and stt["size_mb"] == 672


def test_an_unreachable_server_is_reported(tmp_path):
    snap = make(tmp_path, served=lambda url: None).snapshot(RuntimeConfig())
    assert snap["server"] == {"url": RuntimeConfig().base_url, "reachable": False, "models": []}
    assert not any(r["served"] for r in snap["roles"].values())


def test_download_reports_progress_then_ready(tmp_path):
    events, ready = [], []
    manager = make(tmp_path, events=events, on_ready=ready.append)
    manager.start_download("parakeet-tdt-0.6b-v3-int8")
    assert events[-1] == {
        "type": "model_progress",
        "id": "parakeet-tdt-0.6b-v3-int8",
        "state": "ready",
        "done": 0,
        "total": 0,
    }
    assert events[0]["state"] == "downloading"
    assert [e.id for e in ready] == ["parakeet-tdt-0.6b-v3-int8"]
    snap = manager.snapshot(RuntimeConfig())
    assert next(s for s in snap["speech"] if s["role"] == "stt")["state"] == "ready"


def test_only_speech_models_from_the_list_are_downloaded(tmp_path):
    events = []
    manager = make(tmp_path, events=events)
    for model_id in ("holo-3.1-9b", "../../etc", "not-in-the-list"):
        manager.start_download(model_id)
    assert [e["state"] for e in events] == ["error"] * 3


def test_a_failed_download_says_why(tmp_path):
    def broken(entry, root, progress=None):
        raise DownloadError("hash mismatch")

    events = []
    make(tmp_path, fetch=broken, events=events).start_download("piper-uk_UA-lada-x_low")
    assert events == [
        {
            "type": "model_progress",
            "id": "piper-uk_UA-lada-x_low",
            "state": "error",
            "done": 0,
            "total": 0,
            "message": "hash mismatch",
        }
    ]


class Part:
    def __init__(self):
        self.model = "old"
        self.client = type("C", (), {"base_url": "http://localhost:1/v1"})()


def test_settings_update_reaches_the_running_models(tmp_path, monkeypatch):
    monkeypatch.setenv("CANOPY_DATA_DIR", str(tmp_path))
    for var in ("CANOPY_HANDS_MODEL", "CANOPY_TALKER_MODEL", "CANOPY_LLM_URL"):
        monkeypatch.delenv(var, raising=False)
    out = []
    hands, talker = Part(), Part()
    server = Server(
        Profile.STANDARD,
        None,
        out.append,
        spawn=lambda fn: fn(),
        models=make(tmp_path / "models"),
        parts={"hands": hands, "talker": talker, "judge": None},
    )
    server.handle(
        {
            "type": "settings_update",
            "settings": {"hands_model": "holo-3.1-4b", "base_url": "http://127.0.0.1:8080/v1"},
        }
    )
    assert hands.model == "holo-3.1-4b"
    assert talker.model == RuntimeConfig().talker_model
    assert hands.client.base_url == talker.client.base_url == "http://127.0.0.1:8080/v1"
    assert out[-1]["type"] == "models"
    assert json.loads(Path(tmp_path, "settings.json").read_text())["hands_model"] == "holo-3.1-4b"


def test_a_refused_setting_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("CANOPY_DATA_DIR", str(tmp_path))
    out, hands = [], Part()
    server = Server(Profile.STANDARD, None, out.append, parts={"hands": hands})
    server.handle({"type": "settings_update", "settings": {"base_url": "https://cloud.test/v1"}})
    assert hands.client.base_url == "http://localhost:1/v1"
    assert out[-1]["type"] == "error"


def test_models_request_goes_through_the_writer(tmp_path):
    import io

    buf = io.StringIO()
    server = Server(
        Profile.STANDARD, None, Writer(buf), spawn=lambda fn: fn(), models=make(tmp_path)
    )
    server.handle_line('{"type":"models_request"}')
    assert json.loads(buf.getvalue())["type"] == "models"


def test_choosing_another_hands_model_brings_its_point_format(tmp_path, monkeypatch):
    from canopy_core.models.router import ModelRouter

    monkeypatch.setenv("CANOPY_DATA_DIR", str(tmp_path))
    for var in ("CANOPY_HANDS_MODEL", "CANOPY_HANDS_COORDS"):
        monkeypatch.delenv(var, raising=False)
    router = ModelRouter(load_manifest(), Profile.MAX)
    hands = Part()
    hands.coords = "pixel"
    server = Server(
        Profile.MAX,
        None,
        [].append,
        spawn=lambda fn: fn(),
        parts={"hands": hands},
        build_config=lambda saved: RuntimeConfig.from_env(
            saved, router.defaults(), router.coords_for
        ),
    )
    server.handle(
        {
            "type": "settings_update",
            "settings": {"hands_model": "hf.co/Hcompany/Holo4-35B-A3B-GGUF"},
        }
    )
    assert hands.model == "hf.co/Hcompany/Holo4-35B-A3B-GGUF"
    assert hands.coords == "norm1000"
