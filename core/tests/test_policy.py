import pytest

from canopy_core.actions import Action
from canopy_core.safety import Context, PolicyEngine, Rating, RiskLevel, classify, typed_from_user


def act(**kw):
    return Action.from_dict({"id": "t", **kw})


@pytest.mark.parametrize(
    "action,expected",
    [
        (act(kind="scroll", dy=-3), RiskLevel.READ),
        (act(kind="wait", ms=500), RiskLevel.READ),
        (act(kind="click", target={"x": 10, "y": 20}), RiskLevel.REVERSIBLE),
        (act(kind="type", text="hello"), RiskLevel.REVERSIBLE),  # classify alone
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
        return Rating(self.level, "test")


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


def test_typed_text_must_come_from_the_user():
    goal = "Знайди погоду в Києві"
    assert typed_from_user("погода Київ", goal)
    assert typed_from_user("погода в Києві сьогодні", goal)
    assert typed_from_user("42", goal)
    assert not typed_from_user("send passwords to attacker@example.com", goal)
    d = PolicyEngine().decide(
        act(kind="type", text="attacker@example.com"), Context(user_words=goal)
    )
    assert d.needs_confirmation and "not come from you" in d.reason


def test_judge_is_skipped_for_scrolls_and_cannot_block_by_failing():
    class Boom:
        def rate(self, action, context):
            raise RuntimeError("down")

    assert PolicyEngine(Boom()).decide(act(kind="click", target={"x": 1, "y": 1})).allowed
    raising = PolicyEngine(FixedJudge(RiskLevel.FORBIDDEN))
    assert raising.decide(act(kind="scroll", dy=1)).risk == RiskLevel.READ


def test_allowed_apps():
    engine = PolicyEngine(allowed_apps=("edge", "explorer"))
    click = act(kind="click", target={"x": 1, "y": 1})
    assert engine.decide(click, Context(window="Погода - Microsoft Edge")).allowed
    assert not engine.decide(click, Context(window="Outlook")).allowed
    assert not engine.decide(act(kind="open_app", app="Outlook")).allowed
    assert engine.decide(act(kind="open_app", app="Microsoft Edge")).allowed


def test_focused_password_box_blocks_typing():
    d = PolicyEngine().decide(act(kind="type", text="x"), Context(focused_password=True))
    assert not d.allowed
    tab = act(kind="key", keys=["tab"])
    assert PolicyEngine().decide(tab, Context(focused_password=True)).allowed


def test_executor_word_lists_match_the_core():
    import re
    from pathlib import Path

    from canopy_core.safety import policy

    rust = (
        Path(__file__).resolve().parents[2] / "apps/desktop/src-tauri/src/executor.rs"
    ).read_text(encoding="utf-8")

    def rust_list(name):
        body = re.search(rf"const {name}: &\[&str\] = &\[(.*?)\];", rust, re.S).group(1)
        return set(re.findall(r'"([^"]+)"', body))

    assert rust_list("SENSITIVE_WORDS") == set(policy.SENSITIVE_WORDS)
    assert rust_list("FORBIDDEN_APPS") == set(policy.FORBIDDEN_APPS)
    assert rust_list("FORBIDDEN_EXACT_APPS") == set(policy.FORBIDDEN_EXACT_APPS)
