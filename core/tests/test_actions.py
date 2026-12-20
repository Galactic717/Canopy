import json
from pathlib import Path

import pytest

from canopy_core.actions import Action, ActionError, ActionKind

SCHEMA = Path(__file__).resolve().parents[2] / "protocol" / "schema" / "action.schema.json"


def test_kinds_match_schema():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert {k.value for k in ActionKind} == set(schema["properties"]["kind"]["enum"])


def test_click_on_element():
    a = Action.from_dict(
        {"id": "a1", "kind": "click", "target": {"role": "button", "name": "Save"}}
    )
    assert a.kind is ActionKind.CLICK
    assert a.target.name == "Save"


def test_keys_are_lowercased():
    a = Action.from_dict({"id": "a2", "kind": "key", "keys": ["Cmd", "S"]})
    assert a.keys == ("cmd", "s")


@pytest.mark.parametrize(
    "data",
    [
        {"kind": "click", "target": {"x": 1, "y": 2}},
        {"id": "a", "kind": "fly"},
        {"id": "a", "kind": "click"},
        {"id": "a", "kind": "type"},
        {"id": "a", "kind": "click", "target": {"x": 1}},
        {"id": "a", "kind": "wait", "ms": 120_000},
        {"id": "a", "kind": "wait", "ms": 10, "shell": "rm -rf /"},
    ],
)
def test_rejects_bad_actions(data):
    with pytest.raises(ActionError):
        Action.from_dict(data)
