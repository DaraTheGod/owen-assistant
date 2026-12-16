"""Phase 5: shell allow-list, UI snapshot/find, Settings pages, task step cap, Messenger confirm."""
from __future__ import annotations

import pytest

from owen.core.safety import Safety
from owen.llm.agent import Agent
from owen.skills import messenger, screen, shell, ui
from owen.skills.base import ToolRegistry
from tests.conftest import FakeLLM, call, reply

CFG = {"assistant": {"name": "Owen", "user_title": "sir"}, "agent": {"max_tool_steps": 5}}


def _reg(*mods) -> ToolRegistry:
    reg = ToolRegistry()
    for m in mods:
        for t in m.setup({}):
            reg.add(t)
    return reg


async def _no() -> bool:
    return False


async def _deny(summary: str) -> bool:
    return False


class El:
    def __init__(self, kind: str) -> None:
        self.CurrentLocalizedControlType = kind


# ---------------------------------------------------------------- shell
@pytest.mark.parametrize("cmd", ["ipconfig", "git status", "python --version", "dir", "whoami"])
def test_readonly_allowed(cmd):
    assert shell.is_readonly(cmd)


@pytest.mark.parametrize("cmd", ["del x", "dir; rm x", "python script.py", "git push", "dir | more",
                                 "echo $(whoami)", "", "Remove-Item x"])
def test_readonly_refused(cmd):
    assert not shell.is_readonly(cmd)


def test_run_readonly_refuses_without_running(monkeypatch):
    monkeypatch.setattr(shell, "run", lambda *a, **k: pytest.fail("must not run"))
    assert "read-only list" in shell.run_readonly("del x")


async def test_run_command_declined_never_runs(monkeypatch, memory, actions):
    monkeypatch.setattr(shell, "run", lambda *a, **k: pytest.fail("must not run"))
    agent = Agent(FakeLLM(), _reg(shell), memory, CFG, confirm=_deny)
    out = await agent.run_tool("run_command", {"command": "del x"})
    assert "NOT performed" in out


# ---------------------------------------------------------------- settings
@pytest.mark.parametrize("page,uri", [("dark mode", "ms-settings:colors"),
                                      ("bluetooth settings", "ms-settings:bluetooth"),
                                      ("", "ms-settings:")])
def test_settings_uri(page, uri):
    assert ui.settings_uri(page) == uri


# ---------------------------------------------------------------- snapshot / find
def test_snapshot_numbers_and_dedupes(monkeypatch):
    a, b, c = El("button"), El("button"), El("check box")
    monkeypatch.setattr(screen, "visible_elements", lambda: [("OK", a), ("OK", b), ("Dark mode", c)])
    out = ui.snapshot()
    assert "1. OK (button)" in out and "2. Dark mode (check box)" in out
    assert "3." not in out
    assert ui._find("2") == ("Dark mode", c)
    assert ui._find("9") is None


def test_snapshot_empty(monkeypatch):
    monkeypatch.setattr(screen, "visible_elements", lambda: [])
    assert "look_at_screen" in ui.snapshot()


# ---------------------------------------------------------------- task loop cap
async def test_task_stops_after_step_cap(monkeypatch):
    monkeypatch.setattr(ui, "snapshot", lambda *a, **k: "Elements in the window in front:\n1. OK (button)")
    llm = FakeLLM(*[call("ui_snapshot", {}, cid=str(i)) for i in range(20)])
    ctx = {"llm": llm, "cfg": {}, "tools": _reg(ui)}
    out = await ui.run_task(ctx, "turn on dark mode")
    assert "I'm stuck at" in out
    assert len(llm.calls) == ui.TASK_STEPS


async def test_task_finishes(monkeypatch):
    monkeypatch.setattr(ui, "snapshot", lambda *a, **k: "Elements in the window in front:\n1. OK (button)")
    llm = FakeLLM(call("ui_snapshot", {}), reply("Done, dark mode is on."))
    out = await ui.run_task({"llm": llm, "cfg": {}, "tools": _reg(ui)}, "dark mode")
    assert "dark mode is on" in out


# ---------------------------------------------------------------- messenger
async def test_send_messenger_declined(monkeypatch, memory, actions):
    monkeypatch.setattr(messenger, "send", lambda *a, **k: pytest.fail("must not send"))
    agent = Agent(FakeLLM(), _reg(messenger), memory, CFG, confirm=_deny)
    out = await agent.run_tool("send_messenger", {"contact": "Dara", "message": "hi"})
    assert "NOT performed" in out


def test_messenger_empty_inputs():
    assert "Which chat" in messenger.open_chat("")
    assert "What should" in messenger.send("Dara", "")


# ---------------------------------------------------------------- safety levels
def test_safety_levels():
    reg = _reg(shell, ui, messenger)
    want = {"run_readonly_command": Safety.AUTO, "run_command": Safety.CONFIRM,
            "ui_snapshot": Safety.AUTO, "ui_click": Safety.NOTIFY, "ui_type": Safety.NOTIFY,
            "open_messenger_chat": Safety.NOTIFY, "send_messenger": Safety.CONFIRM}
    for name, level in want.items():
        assert reg.get(name).safety == level, name
