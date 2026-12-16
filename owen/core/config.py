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


def load_config(path: Path | None = None) -> dict[str, Any]:
    load_dotenv(ROOT / ".env")
    DATA.mkdir(exist_ok=True)
    with open(path or ROOT / "config.yaml", encoding="utf-8") as f:
        return _expand_env(yaml.safe_load(f) or {})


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
    faulthandler.enable(_crash_file)
    for noisy in ("httpx", "httpcore", "openai", "faster_whisper"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
