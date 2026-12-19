"""Shared fakes: a scripted LLM backend and a temp memory store."""
from __future__ import annotations

import json
from typing import Any

import pytest

from owen.llm.client import ChatResult
from owen.memory.store import MemoryStore


def reply(text: str) -> dict:
    return {"content": text}


def call(name: str, args: dict | None = None, cid: str = "1") -> dict:
    return {"content": "", "tool_calls": [
        {"id": cid, "function": {"name": name, "arguments": json.dumps(args or {})}}]}


class FakeLLM:
    """Returns scripted messages in order; records each (route, messages, tools)."""

    def __init__(self, *messages: dict) -> None:
        self.script = list(messages)
        self.calls: list[tuple[str, list[dict], Any]] = []

    async def chat(self, route: str, messages: list[dict], tools: list[dict] | None = None,
                   essential: bool = True) -> ChatResult:
        self.calls.append((route, [dict(m) for m in messages], tools))
        msg = self.script.pop(0) if self.script else reply("out of script")
        return ChatResult(msg, f"fake-{route}", 0.0)


@pytest.fixture
def memory(tmp_path):
    m = MemoryStore(tmp_path / "owen.memory.db")
    yield m
    m.close()


@pytest.fixture
def actions(monkeypatch):
    """Capture log_action calls from the agent instead of writing data/actions.log."""
    seen: list[tuple] = []
    monkeypatch.setattr("owen.llm.agent.log_action", lambda *a, **k: seen.append(a))
    return seen


@pytest.fixture(autouse=True)
def no_real_players(monkeypatch):
    """Tests never touch what the user is listening to."""
    from owen.skills import _player
    monkeypatch.setattr(_player, "_run", lambda job, default: default)


@pytest.fixture(autouse=True)
def own_lessons(monkeypatch, tmp_path):
    """Tests never read or write the lessons Owen learned on this laptop."""
    from owen.memory import lessons
    monkeypatch.setattr(lessons.STORE, "path", tmp_path / "lessons.json")
    return lessons.STORE


@pytest.fixture(autouse=True)
def no_live_hearing(monkeypatch):
    """Tests never stream the microphone to the live speech service (a test that needs it passes a fake)."""
    monkeypatch.delenv("ASSEMBLYAI_API_KEY", raising=False)


@pytest.fixture(autouse=True)
def no_real_windows(monkeypatch):
    """Tests never find, focus or type into the user's real windows (a test once searched in their YouTube).
    A test that needs a window patches these itself."""
    from owen.skills import _input
    monkeypatch.setattr(_input, "target_window", lambda: 0)
    monkeypatch.setattr(_input, "foreground", lambda: 0)
    monkeypatch.setattr(_input, "focus_window", lambda hwnd: False)
    monkeypatch.setattr(_input, "_send", lambda *events: True)
