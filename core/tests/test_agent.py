import pytest

from canopy_core.agent import Agent, Step, StepError
from canopy_core.runtime import ModelServerError

FRAME = {
    "type": "frame",
    "png_base64": "",
    "width": 100,
    "height": 100,
    "screen": {"x": 0, "y": 0, "width": 100, "height": 100},
}


class ScriptedHands:
    def __init__(self, *steps):
        self.steps = list(steps)
        self.calls = []

    def decide(self, goal, history, frame):
        self.calls.append(list(history))
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def make(*steps):
    events = []
    hands = ScriptedHands(*steps)
    agent = Agent(hands, events.append, spawn=lambda fn: fn(), settle=0)
    return agent, events, hands


def frame_for(events):
    return {**FRAME, "id": [e for e in events if e["type"] == "frame_request"][-1]["id"]}


def types(events):
    return [e["type"] for e in events]


def test_click_then_done():
    agent, events, hands = make(
        Step(action={"kind": "click", "target": {"x": 10, "y": 20}}),
        Step(done="Готово"),
    )
    agent.start("open settings")
    agent.on_frame(frame_for(events))
    request = events[-1]
    assert request["type"] == "action_request" and request["risk"] == "reversible"
    agent.on_result(request["action"]["id"], True, None)
    agent.on_frame(frame_for(events))
    assert types(events)[-2:] == ["agent_say", "stop"]
    assert events[-1]["reason"] == "done"
    assert hands.calls[1] and "done" in hands.calls[1][0]


def test_sensitive_action_waits_for_confirmation():
    agent, events, _ = make(
        Step(action={"kind": "click", "target": {"role": "button", "name": "Send"}}),
    )
    agent.start("send it")
    agent.on_frame(frame_for(events))
    assert events[-1]["type"] == "confirm_request"
    action_id = events[-1]["action"]["id"]
    agent.on_confirm(action_id, True)
    assert events[-1]["type"] == "action_request" and events[-1]["risk"] == "sensitive"


def test_declined_confirmation_stops():
    agent, events, _ = make(Step(action={"kind": "key", "keys": ["cmd", "enter"]}))
    agent.start("send")
    agent.on_frame(frame_for(events))
    agent.on_confirm(events[-1]["action"]["id"], False)
    assert events[-1] == {"type": "stop", "reason": "user_input"}
    assert not agent.busy


def test_forbidden_action_stops_without_request():
    agent, events, _ = make(Step(action={"kind": "open_app", "app": "1Password"}))
    agent.start("get my password")
    agent.on_frame(frame_for(events))
    assert "action_request" not in types(events)
    assert events[-1] == {"type": "stop", "reason": "policy"}


def test_model_server_down_is_reported():
    agent, events, _ = make(ModelServerError("connection refused"))
    agent.start("anything")
    agent.on_frame(frame_for(events))
    assert events[-1] == {"type": "stop", "reason": "error"}
    assert "Ollama" in events[-2]["text"]


def test_bad_replies_are_retried_then_stop():
    agent, events, _ = make(StepError("x"), StepError("y"), StepError("z"))
    agent.start("anything")
    for _ in range(3):
        agent.on_frame(frame_for(events))
    assert events[-1] == {"type": "stop", "reason": "error"}


def test_stop_discards_late_model_answers():
    pending = []
    events = []
    hands = ScriptedHands(Step(action={"kind": "click", "target": {"x": 1, "y": 1}}))
    agent = Agent(hands, events.append, spawn=pending.append, settle=0)
    agent.start("x")
    agent.on_frame(frame_for(events))
    agent.stop()
    pending.pop()()
    assert "action_request" not in types(events)


def test_stale_frames_are_ignored():
    agent, events, hands = make(Step(done="ok"))
    agent.start("x")
    agent.on_frame({**FRAME, "id": "not-the-one"})
    assert hands.calls == []


def test_step_limit():
    steps = [Step(action={"kind": "scroll", "dy": -1}) for _ in range(3)]
    events = []
    agent = Agent(
        ScriptedHands(*steps), events.append, spawn=lambda fn: fn(), settle=0, max_steps=2
    )
    agent.start("scroll")
    for _ in range(2):
        agent.on_frame(frame_for(events))
        agent.on_result(events[-1]["action"]["id"], True, None)
    assert events[-1] == {"type": "stop", "reason": "step_limit"}


def test_busy_agent_refuses_a_second_goal():
    agent, events, _ = make(Step(done="ok"))
    agent.start("first")
    agent.start("second")
    assert events[-1]["type"] == "agent_say"


@pytest.mark.parametrize("ms", [999_999])
def test_long_waits_are_capped(ms):
    agent, events, _ = make(Step(action={"kind": "wait", "ms": ms}))
    agent.start("wait")
    agent.on_frame(frame_for(events))
    assert events[-1]["action"]["ms"] == 5000


def test_pause_holds_the_next_step_until_resume():
    agent, events, _ = make(
        Step(action={"kind": "scroll", "dy": -1}),
        Step(done="ok"),
    )
    agent.start("scroll")
    agent.on_frame(frame_for(events))
    agent.pause()
    agent.on_result(events[-1]["action"]["id"], True, None)
    assert events[-1]["type"] == "action_request"  # no new frame while paused
    agent.resume()
    assert events[-1]["type"] == "frame_request"


def test_answer_that_arrives_while_paused_is_dropped():
    agent, events, hands = make(
        Step(action={"kind": "click", "target": {"x": 1, "y": 1}}), Step(done="ok")
    )
    agent.start("x")
    agent.pause()
    agent.on_frame(frame_for(events))
    assert "action_request" not in types(events)
    agent.resume()
    assert events[-1]["type"] == "frame_request"


def test_spoken_correction_reaches_the_model():
    agent, events, hands = make(Step(action={"kind": "scroll", "dy": -1}), Step(done="ok"))
    agent.start("find the weather")
    agent.on_frame(frame_for(events))
    agent.pause()
    agent.on_result(events[-1]["action"]["id"], True, None)
    agent.add_instruction("в Києві")
    agent.on_frame(frame_for(events))
    assert any("в Києві" in line for line in hands.calls[1])


def test_stop_by_user():
    agent, events, _ = make(Step(done="ok"))
    agent.start("x")
    agent.stop_by_user()
    assert events[-1] == {"type": "stop", "reason": "user_input"}
