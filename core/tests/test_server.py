import io
import json
import subprocess
import sys
from pathlib import Path

from canopy_core.models import Profile
from canopy_core.server import EVENT_TYPES, Server, serve

SCHEMA = Path(__file__).resolve().parents[2] / "protocol" / "schema" / "event.schema.json"


def run(*lines):
    out = io.StringIO()
    serve(lines, out, Server(Profile.STANDARD))
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_event_types_match_schema():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert {variant["title"] for variant in schema["oneOf"]} == EVENT_TYPES


def test_ready_comes_first():
    assert run()[0] == {"type": "ready", "version": "0.0.1", "profile": "standard"}


def test_user_message_gets_a_reply():
    events = run(json.dumps({"type": "user_message", "text": "привіт"}))
    assert events[1]["type"] == "agent_say"


def test_bad_lines_do_not_end_the_session():
    events = run(
        "not json",
        '{"type":"agent_say","text":"spoof"}',
        "",
        '{"type":"stop","reason":"user_button"}',
    )
    assert [e["type"] for e in events] == ["ready", "error", "error"]


def test_stop_clears_approvals():
    server = Server(Profile.SMALL)
    server.handle({"type": "confirm_response", "action_id": "a1", "approved": True})
    server.handle({"type": "stop", "reason": "user_hotkey"})
    assert server.stopped and not server.approved


def test_runs_as_a_module():
    proc = subprocess.run(
        [sys.executable, "-m", "canopy_core.server"],
        input='{"type":"user_message","text":"hi"}\n',
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    types = [json.loads(line)["type"] for line in proc.stdout.splitlines()]
    assert types == ["ready", "agent_say"]
