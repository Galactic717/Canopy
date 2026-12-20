import pytest

from canopy_core.agent.hands import FrameInfo, StepError, first_json_object, parse_step

FRAME = FrameInfo(png_base64="", width=1280, height=800, screen=(0, 0, 1440, 900))


def test_first_json_object_skips_prose_and_braces_in_strings():
    text = 'Sure! {"thought": "use {braces}", "action": {"kind": "wait", "ms": 10}} trailing'
    assert first_json_object(text)["action"]["kind"] == "wait"


def test_no_json_is_an_error():
    with pytest.raises(StepError):
        first_json_object("I will click the button")


def test_pixels_are_mapped_to_the_screen():
    step = parse_step(
        '{"action": {"kind": "click", "target": {"x": 640, "y": 400}}}', "pixel", FRAME
    )
    assert step.action["target"] == {"x": 720.0, "y": 450.0}


def test_norm1000_coordinates():
    step = parse_step(
        '{"action": {"kind": "click", "target": {"x": 500, "y": 500}}}', "norm1000", FRAME
    )
    assert step.action["target"] == {"x": 720.0, "y": 450.0}


def test_point_outside_the_screenshot_is_rejected():
    with pytest.raises(StepError):
        parse_step('{"action": {"kind": "click", "target": {"x": 5000, "y": 1}}}', "pixel", FRAME)


def test_done():
    assert parse_step('{"done": "Погода: +3°C"}', "pixel", FRAME).done == "Погода: +3°C"


def test_windows_prompt_mentions_ctrl():
    from canopy_core.agent.hands import ModelHands

    hands = ModelHands(client=None, model="m", platform="win32")
    system = hands.messages("goal", [], FRAME)[0]["content"]
    assert "Windows" in system and "ctrl" in system


ELEMENTS = (
    __import__("canopy_core.agent.hands", fromlist=["Element"]).Element(
        id=7, role="button", name="Надіслати", x=1000, y=500, width=100, height=40
    ),
)
WITH_ELEMENTS = FrameInfo(
    png_base64="", width=1280, height=800, screen=(0, 0, 1440, 900), elements=ELEMENTS
)


def test_element_target_carries_the_real_name():
    step = parse_step(
        '{"action": {"kind": "click", "target": {"element": 7}}}', "pixel", WITH_ELEMENTS
    )
    assert step.action["target"] == {"x": 1050.0, "y": 520.0, "role": "button", "name": "Надіслати"}


def test_unknown_element_is_an_error():
    with pytest.raises(StepError):
        parse_step(
            '{"action": {"kind": "click", "target": {"element": 99}}}', "pixel", WITH_ELEMENTS
        )


def test_batch_is_capped_at_three():
    text = '{"actions": [' + ",".join(['{"kind": "wait", "ms": 1}'] * 5) + "]}"
    step = parse_step(text, "pixel", FRAME)
    assert len(step.actions) == 3


def test_element_list_uses_the_models_coordinates():
    from canopy_core.agent.hands import element_list

    assert "(933, 462)" in element_list(WITH_ELEMENTS, "pixel")
    assert "(729, 578)" in element_list(WITH_ELEMENTS, "norm1000")
