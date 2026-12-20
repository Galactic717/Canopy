import json

from canopy_core.models import Profile
from canopy_core.models.router import ModelRouter, Role, load_manifest
from canopy_core.runtime import ChatClient, RuntimeConfig, strip_thinking


def test_each_profile_defaults_to_names_the_server_knows(monkeypatch):
    for var in ("CANOPY_HANDS_MODEL", "CANOPY_TALKER_MODEL", "CANOPY_JUDGE_MODEL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.delenv("CANOPY_HANDS_COORDS", raising=False)
    for profile in Profile:
        router = ModelRouter(load_manifest(), profile)
        config = RuntimeConfig.from_env({}, router.defaults(), router.coords_for)
        for role in (Role.HANDS, Role.TALKER, Role.JUDGE):
            entry = router.pick(role)
            assert entry.pull, f"{entry.id} needs a pull name"
            assert getattr(config, f"{role.value}_model") == entry.pull
        assert config.coords == "norm1000"


def test_max_profile_uses_holo4():
    assert ModelRouter(load_manifest(), Profile.MAX).pick(Role.HANDS).id == "holo4-35b-a3b"


def test_point_format_follows_the_model_unless_set(monkeypatch):
    router = ModelRouter(load_manifest(), Profile.STANDARD)
    monkeypatch.delenv("CANOPY_HANDS_COORDS", raising=False)
    monkeypatch.delenv("CANOPY_HANDS_MODEL", raising=False)
    unknown = RuntimeConfig.from_env({"hands_model": "my-own-model"}, {}, router.coords_for)
    assert unknown.coords == "norm1000"  # the built-in default
    saved = RuntimeConfig.from_env({"coords": "pixel"}, router.defaults(), router.coords_for)
    assert saved.coords == "pixel"
    monkeypatch.setenv("CANOPY_HANDS_COORDS", "norm1")
    assert RuntimeConfig.from_env({"coords": "pixel"}, {}, router.coords_for).coords == "norm1"


def test_only_redistributable_hands_models():
    for entry in load_manifest():
        assert "NC" not in entry.license, entry.id


def test_strip_thinking():
    assert strip_thinking('<think>hmm</think>\n{"done": "ok"}') == '{"done": "ok"}'
    assert strip_thinking('reasoning</think>{"a": 1}') == '{"a": 1}'
    assert strip_thinking('{"a": 1}') == '{"a": 1}'
    assert strip_thinking("<think>never ends") == ""


def test_requests_ask_for_no_thinking(monkeypatch):
    sent = {}

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, *args):
            return json.dumps(
                {"choices": [{"message": {"content": "<think>x</think>hi"}}]}
            ).encode()

    def fake_urlopen(request, timeout):
        sent.update(json.loads(request.data))
        return Reply()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    assert ChatClient("http://localhost:1/v1").chat("m", []) == "hi"
    assert sent["reasoning_effort"] == "none"
