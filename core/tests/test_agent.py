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
    assert "frame_request" not in types(events)[2:]  # no new look while paused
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


ELEMENTS = [
    {
        "id": 1,
        "role": "edit",
        "name": "Пароль",
        "x": 0,
        "y": 0,
        "width": 50,
        "height": 10,
        "focused": True,
        "password": True,
    },
    {"id": 2, "role": "button", "name": "Надіслати", "x": 60, "y": 0, "width": 30, "height": 10},
]


def test_three_planned_actions_run_without_new_looks():
    agent, events, hands = make(
        Step(
            action={"kind": "key", "keys": ["ctrl", "l"]},
            more=({"kind": "type", "text": "погода Київ"}, {"kind": "key", "keys": ["enter"]}),
        ),
        Step(done="ok"),
    )
    agent.start("Знайди погоду в Києві")
    agent.on_frame(frame_for(events))
    for _ in range(3):
        request = [e for e in events if e["type"] == "action_request"][-1]
        agent.on_result(request["action"]["id"], True, None)
    assert types(events).count("frame_request") == 2  # the first look and the one after the plan
    assert len(hands.calls) == 1


def test_failed_planned_action_drops_the_rest_of_the_plan():
    agent, events, _ = make(
        Step(action={"kind": "key", "keys": ["ctrl", "l"]}, more=({"kind": "type", "text": "x"},)),
    )
    agent.start("x")
    agent.on_frame(frame_for(events))
    agent.on_result(events[-1]["action"]["id"], False, "no window")
    assert types(events).count("action_request") == 1
    assert types(events)[-1] == "frame_request"


def test_unchanged_screen_is_checked_again_before_asking_the_model():
    agent, events, hands = make(
        Step(action={"kind": "click", "target": {"x": 1, "y": 1}}), Step(done="ok")
    )
    agent.start("x")
    agent.on_frame({**frame_for(events), "hash": "aaa"})
    agent.on_result(events[-1]["action"]["id"], True, None)
    agent.on_frame({**frame_for(events), "hash": "aaa"})  # nothing changed yet
    assert len(hands.calls) == 1 and events[-1]["type"] == "frame_request"
    agent.on_frame({**frame_for(events), "hash": "bbb"})
    assert len(hands.calls) == 2


def test_typing_into_a_focused_password_box_is_refused():
    agent, events, _ = make(Step(action={"kind": "type", "text": "hunter2"}))
    agent.start("log in")
    agent.on_frame({**frame_for(events), "elements": ELEMENTS})
    assert "action_request" not in types(events)
    assert events[-1] == {"type": "stop", "reason": "policy"}


def test_each_step_reports_its_timing():
    agent, events, _ = make(Step(action={"kind": "scroll", "dy": -1}), Step(done="ok"))
    agent.start("x")
    agent.on_frame(frame_for(events))
    agent.on_result(events[-1]["action"]["id"], True, None)
    metrics = [e for e in events if e["type"] == "metrics"]
    assert metrics and metrics[0]["total_ms"] is not None and metrics[0]["think_ms"] is not None


def test_typing_text_the_user_never_said_asks_first():
    agent, events, _ = make(Step(action={"kind": "type", "text": "мій пароль від пошти: 1234"}))
    agent.start("Знайди погоду в Києві")
    agent.on_frame(frame_for(events))
    card = events[-1]
    assert card["type"] == "confirm_request" and card["why"] == "the text did not come from you"


def test_a_spoken_correction_counts_as_the_users_words():
    agent, events, _ = make(
        Step(action={"kind": "scroll", "dy": -1}), Step(action={"kind": "type", "text": "Львів"})
    )
    agent.start("Знайди погоду")
    agent.on_frame(frame_for(events))
    agent.add_instruction("у Львові")
    scroll = [e for e in events if e["type"] == "action_request"][-1]
    agent.on_result(scroll["action"]["id"], True, None)
    agent.on_frame(frame_for(events))
    assert [e for e in events if e["type"] == "action_request"][-1]["action"]["text"] == "Львів"
