"""Your own providers: saved into the config (address) and .env (key), tested, and refused when wrong."""
from __future__ import annotations

import io
import json
import urllib.error

import pytest
import yaml

from owen.core.settings_io import put_yaml_section
from owen.llm import providers as P

CONFIG = """llm:
  providers:
    openrouter:
      base_url: https://openrouter.ai/api/v1
      api_key: ${OPENROUTER_API_KEY}
    ollama:                       # optional local models
      base_url: http://localhost:11434/v1
  # A model is "provider:model".
  routes:
    fast: meta/muse-ember-1.1
voice:
  speak: true
"""


def test_a_new_provider_goes_into_config_yaml_and_the_rest_stays(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text(CONFIG, encoding="utf-8")
    P.save(f, "deepseek", "https://api.deepseek.com/v1")
    text = f.read_text(encoding="utf-8")
    cfg = yaml.safe_load(text)
    assert cfg["llm"]["providers"]["deepseek"] == {"base_url": "https://api.deepseek.com/v1",
                                                   "api_key": "${DEEPSEEK_API_KEY}"}
    assert cfg["llm"]["providers"]["openrouter"]["api_key"] == "${OPENROUTER_API_KEY}"
    assert cfg["llm"]["routes"] == {"fast": "meta/muse-ember-1.1"} and cfg["voice"] == {"speak": True}
    assert '# A model is "provider:model".' in text and "sk-" not in text


def test_saving_again_replaces_the_provider_instead_of_adding_a_second(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text(CONFIG, encoding="utf-8")
    P.save(f, "ollama", "http://localhost:11500/v1")
    P.save(f, "groq", "https://api.groq.com/openai/v1")
    P.save(f, "groq", "https://api.groq.com/openai/v2")
    text = f.read_text(encoding="utf-8")
    cfg = yaml.safe_load(text)["llm"]["providers"]
    assert cfg["ollama"] == {"base_url": "http://localhost:11500/v1"}          # this PC: no key
    assert cfg["groq"]["base_url"].endswith("/v2") and text.count("groq:") == 1
    assert list(cfg) == ["openrouter", "ollama", "groq"]


def test_from_a_checkout_the_provider_goes_into_the_private_file(tmp_path):
    local = tmp_path / "config.local.yaml"
    P.save(local, "anthropic", "https://api.anthropic.com/v1/")
    assert yaml.safe_load(local.read_text(encoding="utf-8")) == {"llm": {"providers": {"anthropic": {
        "base_url": "https://api.anthropic.com/v1/", "api_key": "${ANTHROPIC_API_KEY}"}}}}


def test_put_yaml_section_keeps_windows_line_ends():
    text = CONFIG.replace("\n", "\r\n")
    out = put_yaml_section(text, ["llm", "providers"], "x", {"base_url": '"https://x.ai/v1"'})
    assert "\n" not in out.replace("\r\n", "") and yaml.safe_load(out)["llm"]["providers"]["x"]


@pytest.mark.parametrize("name,url,bad", [
    ("deepseek", "https://api.deepseek.com/v1", False),
    ("ollama", "http://localhost:11434/v1", False),
    ("openrouter", "https://openrouter.ai/api/v1", True),        # has its own key row
    ("Deep Seek", "https://api.deepseek.com/v1", True),
    ("x", "https://a.b/v1", True),
    ("other", "api.example.com/v1", True),
    ("other", "http://api.example.com/v1", True),                 # a key must not travel unencrypted
])
def test_names_and_addresses_are_checked(name, url, bad):
    assert (P.check(name, url) is not None) is bad


class Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_test_lists_the_models_and_sends_the_key_only_as_a_header(monkeypatch):
    seen = {}

    def fake(req, timeout):
        seen["url"], seen["headers"] = req.full_url, dict(req.header_items())
        return Answer(json.dumps({"data": [{"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}]}).encode())
    monkeypatch.setattr("urllib.request.urlopen", fake)
    assert P.list_models("https://api.deepseek.com/v1/", "sk-test") == ["deepseek-chat", "deepseek-reasoner"]
    assert seen["url"] == "https://api.deepseek.com/v1/models"
    assert seen["headers"]["Authorization"] == "Bearer sk-test" and "sk-test" not in seen["url"]


def test_anthropic_gets_its_own_headers(monkeypatch):
    seen = {}

    def fake(req, timeout):
        seen.update(dict(req.header_items()))
        return Answer(b'{"data": [{"id": "claude-haiku-5-5"}]}')
    monkeypatch.setattr("urllib.request.urlopen", fake)
    assert P.list_models("https://api.anthropic.com/v1/", "k") == ["claude-haiku-5-5"]
    assert seen["X-api-key"] == "k" and seen["Anthropic-version"]


@pytest.mark.parametrize("error,words", [
    (urllib.error.HTTPError("u", 401, "no", {}, None), "refused the key"),
    (urllib.error.HTTPError("u", 404, "no", {}, None), "not at this address"),
    (urllib.error.URLError("down"), "Couldn't reach"),
])
def test_a_failed_test_says_why_without_the_key(monkeypatch, error, words):
    def fake(req, timeout):
        raise error
    monkeypatch.setattr("urllib.request.urlopen", fake)
    with pytest.raises(P.ProviderError) as e:
        P.list_models("https://api.example.com/v1", "sk-secret-123")
    assert words in str(e.value) and "sk-secret" not in str(e.value)


def test_ollama_that_is_off_is_named():
    with pytest.raises(P.ProviderError) as e:
        P.list_models("http://127.0.0.1:9/v1", timeout=2)
    assert "Ollama" in str(e.value)


def test_a_model_of_a_provider_not_set_up_is_found():
    providers = {"openrouter": {}, "deepseek": {}}
    assert P.unknown(["deepseek:deepseek-chat", "meta/muse-ember-1.1", "qwen/x:free", "anthropic:claude"],
                     providers) == ["anthropic"]
    assert P.env_name("my-llm") == "MY_LLM_API_KEY"
