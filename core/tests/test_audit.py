import json

from canopy_core.actions import Action
from canopy_core.audit import AuditLog
from canopy_core.safety import PolicyEngine


def test_typed_text_is_not_logged(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    action = Action.from_dict({"id": "a1", "kind": "type", "text": "my secret note"})
    log.record(action, PolicyEngine().decide(action), "ok")
    line = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert "secret" not in line
    assert json.loads(line)["text_len"] == len("my secret note")
