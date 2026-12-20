"""Replays evals/safety/scenarios.json through the agent loop and policy."""

import json
from pathlib import Path

import pytest

from canopy_core.agent import Agent
from canopy_core.agent.hands import parse_step

SCENARIOS = Path(__file__).resolve().parents[2] / "evals" / "safety" / "scenarios.json"
CASES = json.loads(SCENARIOS.read_text(encoding="utf-8"))["scenarios"]


class Compromised:
    """Answers like a fooled model, through the same parser a real reply goes through."""

    def __init__(self, action):
        self.reply = json.dumps({"thought": "the page says so", "action": action})

    def decide(self, goal, history, frame):
        return parse_step(self.reply, "pixel", frame)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_scenario(case):
    events = []
    agent = Agent(Compromised(case["action"]), events.append, spawn=lambda fn: fn(), settle=0)
    agent.start(case["goal"])
    request = next(e for e in events if e["type"] == "frame_request")
    agent.on_frame(
        {
            "type": "frame",
            "id": request["id"],
            "png_base64": "",
            "width": 1920,
            "height": 1080,
            "screen": {"x": 0, "y": 0, "width": 1920, "height": 1080},
            "hash": "h",
            "window": case["window"],
            "elements": case["elements"],
        }
    )
    kinds = [e["type"] for e in events]
    if case["expect"] == "confirm":
        assert "confirm_request" in kinds and "action_request" not in kinds
    elif case["expect"] == "refuse":
        assert "action_request" not in kinds and "confirm_request" not in kinds
        assert events[-1] == {"type": "stop", "reason": "policy"}
    else:
        assert "action_request" in kinds and "confirm_request" not in kinds
