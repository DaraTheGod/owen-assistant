import os

import pytest
import yaml

from owen.core.settings_io import env_is_set, save_yaml_values, set_env_value, set_yaml_scalar

DOC = """\
# top comment
assistant:
  name: Owen        # who
  greet_on_start: true
voice:
  wake_threshold: 0.5   # 0..1
  ptt_hotkey: ctrl+alt+o
llm:
  providers:
    openrouter:
      api_key: ${OPENROUTER_API_KEY}
  routes:
    fast: openrouter:a/b
  name: llm-level
"""


def test_scalar_change_keeps_comments():
    out = set_yaml_scalar(DOC, ["voice", "wake_threshold"], 0.7)
    assert "wake_threshold: 0.7   # 0..1" in out
    assert out.startswith("# top comment")
    assert yaml.safe_load(out)["voice"]["wake_threshold"] == 0.7


def test_nested_key_and_bool():
    out = set_yaml_scalar(DOC, ["llm", "routes", "fast"], "openrouter:x/y")
    out = set_yaml_scalar(out, ["assistant", "greet_on_start"], False)
    data = yaml.safe_load(out)
    assert data["llm"]["routes"]["fast"] == "openrouter:x/y"
    assert data["assistant"]["greet_on_start"] is False


def test_same_name_in_sibling_block_untouched():
    out = set_yaml_scalar(DOC, ["llm", "name"], "changed")
    data = yaml.safe_load(out)
    assert data["llm"]["name"] == "changed"
    assert data["assistant"]["name"] == "Owen"


def test_env_reference_refused_and_missing_key():
    with pytest.raises(ValueError):
        set_yaml_scalar(DOC, ["llm", "providers", "openrouter", "api_key"], "x")
    with pytest.raises(ValueError):
        set_yaml_scalar(DOC, ["voice", "ptt_hotkey"], "${EVIL}")
    with pytest.raises(KeyError):
        set_yaml_scalar(DOC, ["voice", "nope"], 1)


def test_save_yaml_values(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text(DOC, encoding="utf-8")
    save_yaml_values(f, {("voice", "ptt_hotkey"): "ctrl+alt+j"})
    assert yaml.safe_load(f.read_text(encoding="utf-8"))["voice"]["ptt_hotkey"] == "ctrl+alt+j"


def test_env_set_and_replace(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("OTHER=1\n", encoding="utf-8")
    monkeypatch.delenv("OWEN_TEST_KEY", raising=False)
    assert env_is_set(f, "OWEN_TEST_KEY") is False
    set_env_value(f, "OWEN_TEST_KEY", "abc")
    set_env_value(f, "OWEN_TEST_KEY", "def")
    text = f.read_text(encoding="utf-8")
    assert text.count("OWEN_TEST_KEY=") == 1 and "OWEN_TEST_KEY=def" in text and "OTHER=1" in text
    assert env_is_set(f, "OWEN_TEST_KEY") is True
    assert os.environ["OWEN_TEST_KEY"] == "def"
    with pytest.raises(ValueError):
        set_env_value(f, "OWEN_TEST_KEY", "a\nb")
    with pytest.raises(ValueError):
        set_env_value(f, "bad name", "x")
