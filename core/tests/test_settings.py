import json

import pytest

from canopy_core import settings
from canopy_core.runtime import RuntimeConfig, is_served


def test_save_merges_and_load_reads(tmp_path):
    path = tmp_path / "settings.json"
    settings.save({"hands_model": "holo-3.1-4b"}, path)
    merged = settings.save({"judge_model": "qwen3.5:2b"}, path)
    assert merged == {"hands_model": "holo-3.1-4b", "judge_model": "qwen3.5:2b"}
    assert settings.load(path) == merged


@pytest.mark.parametrize(
    "update",
    [
        {"base_url": "https://example.com/v1"},  # screenshots would leave the computer
        {"base_url": "file:///etc/passwd"},
        {"hands_model": "a b"},
        {"hands_model": "--help"},
        {"coords": "inches"},
        {"shell": "rm"},
        {"talker_model": 5},
    ],
)
def test_bad_values_are_refused(tmp_path, update):
    with pytest.raises(settings.SettingsError):
        settings.save(update, tmp_path / "settings.json")
    assert not (tmp_path / "settings.json").exists()


def test_a_remote_server_needs_the_opt_in(tmp_path, monkeypatch):
    monkeypatch.setenv("CANOPY_ALLOW_REMOTE_LLM", "1")
    saved = settings.save({"base_url": "http://192.168.1.20:11434/v1/"}, tmp_path / "s.json")
    assert saved["base_url"] == "http://192.168.1.20:11434/v1"


def test_a_broken_file_is_ignored(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"hands_model": "ok-model", "base_url": "http://evil.test"}))
    assert settings.load(path) == {"hands_model": "ok-model"}
    path.write_text("{not json")
    assert settings.load(path) == {}


def test_environment_beats_saved_settings(monkeypatch):
    monkeypatch.setenv("CANOPY_HANDS_MODEL", "from-env")
    monkeypatch.delenv("CANOPY_JUDGE_MODEL", raising=False)
    config = RuntimeConfig.from_env({"hands_model": "saved", "judge_model": "saved-judge"})
    assert config.hands_model == "from-env"
    assert config.judge_model == "saved-judge"


def test_served_names():
    assert is_served("holo-3.1-9b", ["holo-3.1-9b:latest"])
    assert is_served("qwen3.5:9b", ["qwen3.5:9b"])
    assert not is_served("qwen3.5", ["qwen3.5:4b"])  # Ollama would look for :latest
    assert not is_served("qwen3.5:9b", ["qwen3.5:4b"])
