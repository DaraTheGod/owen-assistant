"""Your own model providers (DeepSeek, Anthropic, OpenAI, Groq, Gemini, Mistral, Ollama, any OpenAI-compatible one).

The Control Center uses this to add one: the address goes in the config, the key only in .env (as ${NAME}), and
"Test" asks the provider for its model list (free, no tokens). Keys are never logged or put in error messages.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import yaml

from owen.core.settings_io import put_yaml_section, save_local_values


@dataclass(frozen=True)
class Preset:
    label: str
    base_url: str
    keys_page: str = ""          # where to make a key; empty = no key needed
    example: str = ""            # a model name to start with (the provider's list has the current ones)


PRESETS: dict[str, Preset] = {
    "deepseek": Preset("DeepSeek", "https://api.deepseek.com/v1", "https://platform.deepseek.com/api_keys",
                       "deepseek-chat"),
    "anthropic": Preset("Anthropic (Claude)", "https://api.anthropic.com/v1/",
                        "https://console.anthropic.com/settings/keys", "claude-haiku-5-5"),
    "openai": Preset("OpenAI", "https://api.openai.com/v1", "https://platform.openai.com/api-keys"),
    "groq": Preset("Groq", "https://api.groq.com/openai/v1", "https://console.groq.com/keys"),
    "gemini": Preset("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai/",
                     "https://aistudio.google.com/apikey"),
    "mistral": Preset("Mistral", "https://api.mistral.ai/v1", "https://console.mistral.ai/api-keys"),
    "ollama": Preset("Ollama (on this PC, free)", "http://localhost:11434/v1", "", "llama3.2"),
}
BUILT_IN = "openrouter"          # has its own key row; not edited here
_NAME = re.compile(r"[a-z][a-z0-9_-]{1,23}")
_LOCAL = {"localhost", "127.0.0.1", "::1"}


class ProviderError(Exception):
    """A message for the user (never contains the key)."""


def env_name(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "_", name.upper()) + "_API_KEY"


def check(name: str, base_url: str) -> str | None:
    """What is wrong with this name and address, or None."""
    if name == BUILT_IN:
        return "OpenRouter is already set up: its key is in the Keys row above."
    if not _NAME.fullmatch(name):
        return "Name: 2-24 small letters, digits, - or _, starting with a letter (e.g. deepseek)."
    u = urlparse(base_url)
    if u.scheme not in ("http", "https") or not u.netloc:
        return "Address: a full web address, e.g. https://api.deepseek.com/v1"
    if u.scheme == "http" and (u.hostname or "") not in _LOCAL:
        return "Address: use https:// (a key must not travel unencrypted). Only this PC may use http://."
    return None


def needs_key(base_url: str) -> bool:
    return (urlparse(base_url).hostname or "") not in _LOCAL


def save(file: Path, name: str, base_url: str) -> None:
    """Write the provider into the settings file: config.local.yaml (a git checkout) or config.yaml (installed)."""
    values = {"base_url": base_url}
    if needs_key(base_url):
        values["api_key"] = "${" + env_name(name) + "}"
    if file.name == "config.local.yaml":
        save_local_values(file, {("llm", "providers", name, k): v for k, v in values.items()})
        return
    text = file.read_text(encoding="utf-8")
    new = put_yaml_section(text, ["llm", "providers"], name,
                           {k: (v if k == "api_key" else json.dumps(v)) for k, v in values.items()})
    yaml.safe_load(new)                                     # never write a file that no longer loads
    file.write_text(new, encoding="utf-8")


def list_models(base_url: str, key: str = "", timeout: float = 12) -> list[str]:
    """The provider's model names (GET /models: free). ProviderError with a plain reason when it fails."""
    host = urlparse(base_url).hostname or base_url
    req = urllib.request.Request(base_url.rstrip("/") + "/models", headers={"User-Agent": "Owen"})
    if key:
        req.add_header("Authorization", f"Bearer {key}")
        if host == "api.anthropic.com":                    # Anthropic's own model list wants these
            req.add_header("x-api-key", key)
            req.add_header("anthropic-version", "2023-06-01")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ProviderError(f"{host} refused the key (code {e.code}). Check that it is right and active.") from None
        if e.code == 404:
            raise ProviderError(f"{host} answered, but not at this address. Check the address (often it ends in /v1).") from None
        raise ProviderError(f"{host} answered with error {e.code}. Try again later or check the address.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        local = "" if needs_key(base_url) else " Is Ollama running?"
        raise ProviderError(f"Couldn't reach {host} ({type(e).__name__}).{local}") from None
    except ValueError:
        raise ProviderError(f"{host} answered, but not with a model list. Check the address.") from None
    items = data.get("data", data.get("models", [])) if isinstance(data, dict) else []
    names = [str(m.get("id") or m.get("name") or "") for m in items if isinstance(m, dict)]
    return sorted({n for n in names if n})


def unknown(specs: list[str], providers: dict) -> list[str]:
    """Model names like 'deepseek:x' whose provider isn't set up (they would go to OpenRouter and fail)."""
    out = []
    for spec in specs:
        head, sep, _ = str(spec).partition(":")
        if sep and "/" not in head and head and head not in providers:
            out.append(head)
    return out
