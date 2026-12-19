"""Loads config.yaml and .env."""
from __future__ import annotations

import logging
import logging.handlers
import os
import re
import sys
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

# Installed build (PyInstaller): config, .env and data live next to Owen.exe.
ROOT = (Path(sys.executable).parent if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent.parent.parent)
DATA = ROOT / "data"


_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _expand_env(value: Any) -> Any:
    """Replace ${NAME} in config strings with the environment variable's value."""
    if isinstance(value, str):
        return _ENV_REF.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    return value


# Upgrades keep the user's config.yaml. Where it still holds an old default (not a choice), use the new one.
NEW_DEFAULTS: tuple[tuple[tuple[str, ...], Any, Any], ...] = (
    (("llm", "routes", "fast"), "qwen/qwen4-35b-a3b", "meta/muse-ember-1.1"),
    (("llm", "routes", "vision"), "qwen/qwen4-35b-a3b", "meta/muse-ember-1.1"),
    (("llm", "routes", "control"), "anthropic/claude-haiku-5.5", "meta/muse-ember-1.1"),
    (("voice", "silence_seconds"), 1.3, 1.0),
    (("llm", "max_tokens"), 400, 2000),            # thinking used it up: answers were cut off or empty
)


def upgrade(cfg: dict[str, Any]) -> dict[str, Any]:
    for path, old, new in NEW_DEFAULTS:
        node: Any = cfg
        for key in path[:-1]:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, dict) and node.get(path[-1]) == old:
            node[path[-1]] = new
    return cfg


def merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    """`over` wins, section by section."""
    out = dict(base)
    for k, v in over.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def settings_file(root: Path | None = None) -> Path:
    """Where the Control Center saves. A git checkout (the public repo) keeps personal settings in the git-ignored
    config.local.yaml, so config.yaml stays general for everyone; an installed Owen saves to its own config.yaml."""
    root = root or ROOT
    return root / ("config.local.yaml" if (root / ".git").exists() else "config.yaml")


def load_config(path: Path | None = None) -> dict[str, Any]:
    # .env wins over Windows' own environment variables: a key replaced in the Control Center (which writes .env)
    # must not come back as the old one after a restart (2026-12-19: an expired OPENROUTER_API_KEY was also set
    # in Windows, so the new key in .env would have been ignored at every start).
    load_dotenv(ROOT / ".env", override=True)
    DATA.mkdir(exist_ok=True)
    path = path or ROOT / "config.yaml"
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    # Personal settings (your folders, names, city) go in config.local.yaml next to it: git-ignored, never public.
    local = path.with_name("config.local.yaml")
    if local.exists():
        with open(local, encoding="utf-8") as f:
            cfg = merge(cfg, yaml.safe_load(f) or {})
    return upgrade(_expand_env(cfg))


def setup_logging(level: int = logging.INFO) -> None:
    DATA.mkdir(exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(
            DATA / "owen.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
    ]
    if sys.stderr is not None:  # pythonw.exe has no console
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )
    # A native crash (CUDA, audio driver, Qt) kills Python with no traceback - write one to the log.
    import faulthandler
    global _crash_file
    _crash_file = open(DATA / "crash.log", "a", encoding="utf-8")  # noqa: SIM115 - must stay open
    # Only the thread with the error: Windows reports harmless COM errors this way too, and walking through the frames of
    # the other threads while they run crashed Owen itself (python312.dll, 2026-12-17 and -18, always in mid-report).
    faulthandler.enable(_crash_file, all_threads=False)
    for noisy in ("httpx", "httpcore", "openai", "faster_whisper"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
