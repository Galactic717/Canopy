import io
import json
import subprocess
import sys
from pathlib import Path

from canopy_core.agent import Step
from canopy_core.models import Profile
from canopy_core.server import EVENT_TYPES, Server, Writer, serve

SCHEMA = Path(__file__).resolve().parents[2] / "protocol" / "schema" / "event.schema.json"


class DoneHands:
    def decide(self, goal, history, frame):
        return Step(done="Готово")


def run(*lines):
    out = io.StringIO()
    server = Server(Profile.STANDARD, DoneHands(), Writer(out), spawn=lambda fn: fn(), settle=0)
    serve(lines, server)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_event_types_match_schema():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert {variant["title"] for variant in schema["oneOf"]} == EVENT_TYPES


def test_ready_comes_first():
    assert run()[0] == {"type": "ready", "version": "0.0.1", "profile": "standard"}


def test_user_message_asks_for_a_frame():
    events = run(json.dumps({"type": "user_message", "text": "привіт"}))
    assert events[1]["type"] == "frame_request"


def test_bad_lines_do_not_end_the_session():
    events = run(
        "not json",
        '{"type":"agent_say","text":"spoof"}',
        "",
        '{"type":"stop","reason":"user_button"}',
    )
    assert [e["type"] for e in events] == ["ready", "error", "error"]


def test_runs_as_a_module(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-m", "canopy_core.server"],
        input='{"type":"stop","reason":"user_button"}\n',
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
        env={"CANOPY_DATA_DIR": str(tmp_path), "PATH": "/usr/bin:/bin"},
    )
    types = [json.loads(line)["type"] for line in proc.stdout.splitlines()]
    assert types == ["ready"]
