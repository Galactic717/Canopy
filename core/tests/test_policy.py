import pytest

from canopy_core.actions import Action
from canopy_core.safety import PolicyEngine, RiskLevel, classify


def act(**kw):
    return Action.from_dict({"id": "t", **kw})


@pytest.mark.parametrize(
    "action,expected",
    [
        (act(kind="scroll", dy=-3), RiskLevel.READ),
        (act(kind="wait", ms=500), RiskLevel.READ),
        (act(kind="click", target={"x": 10, "y": 20}), RiskLevel.REVERSIBLE),
        (act(kind="type", text="hello"), RiskLevel.REVERSIBLE),
        (act(kind="click", target={"role": "button", "name": "Send"}), RiskLevel.SENSITIVE),
        (act(kind="click", target={"role": "button", "name": "Видалити"}), RiskLevel.SENSITIVE),
        (act(kind="key", keys=["cmd", "backspace"]), RiskLevel.SENSITIVE),
        (act(kind="open_app", app="1Password 8"), RiskLevel.FORBIDDEN),
        (act(kind="open_app", app="PowerShell"), RiskLevel.FORBIDDEN),
        (act(kind="open_app", app="Windows Terminal"), RiskLevel.FORBIDDEN),
        (act(kind="open_app", app="Microsoft Edge"), RiskLevel.REVERSIBLE),
        (act(kind="key", keys=["Win", "R"]), RiskLevel.SENSITIVE),
        (act(kind="key", keys=["alt", "F4"]), RiskLevel.SENSITIVE),
        (act(kind="key", keys=["control", "c"]), RiskLevel.REVERSIBLE),
        (
            act(kind="click", target={"role": "AXSecureTextField", "name": "Password"}),
            RiskLevel.FORBIDDEN,
        ),
    ],
)
def test_fixed_rules(action, expected):
    assert classify(action)[0] == expected


class FixedJudge:
    def __init__(self, level):
        self.level = level

    def rate(self, action, context):
        return self.level


def test_judge_can_raise():
    d = PolicyEngine(FixedJudge(RiskLevel.SENSITIVE)).decide(
        act(kind="click", target={"x": 1, "y": 1})
    )
    assert d.risk == RiskLevel.SENSITIVE
    assert d.needs_confirmation


def test_judge_cannot_lower():
    d = PolicyEngine(FixedJudge(RiskLevel.READ)).decide(
        act(kind="click", target={"role": "button", "name": "Pay"})
    )
    assert d.risk == RiskLevel.SENSITIVE


def test_forbidden_is_final():
    d = PolicyEngine(FixedJudge(RiskLevel.READ)).decide(act(kind="open_app", app="Bitwarden"))
    assert not d.allowed


def test_typing_after_untrusted_content_needs_confirmation():
    d = PolicyEngine().decide(act(kind="type", text="x"), after_untrusted=True)
    assert d.needs_confirmation


def test_focused_password_box_blocks_typing():
    d = PolicyEngine().decide(act(kind="type", text="x"), focused_password=True)
    assert not d.allowed
    assert PolicyEngine().decide(act(kind="key", keys=["tab"]), focused_password=True).allowed
