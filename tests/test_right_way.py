"""The right tool first (2026-12-19): a picture is drawn at once, not stroke by stroke; closing never opens."""
from __future__ import annotations

import pytest

from owen.skills import _operator, system, ui


@pytest.mark.parametrize("goal, picture", [
    ("go to any website and draw a simple lighthouse for me", True),
    ("make it more detailed and add some colour to the drawing", True),
    ("paint me a cat", True),
    ("draw a house in Paint", False),                # the user named Paint: their choice
    ("open the drawing tool in mspaint", False),
    ("open YouTube and play lofi", False),
])
def test_what_counts_as_a_picture(goal, picture):
    assert ui.drawing_goal(goal) is picture


async def test_computer_task_hands_pictures_to_the_drawing_tool():
    ran: list = []
    ctx = {"tools": {"make_design": object()}}
    t = next(t for t in ui.setup(ctx) if t.name == "computer_task")
    import owen.skills.ui as uimod
    out = await t.run({"goal": "close the terminal and draw a simple lighthouse"})
    assert "make_design" in out and not ran
    assert uimod.drawing_goal("draw a simple lighthouse")


@pytest.mark.parametrize("goal, app, closes", [
    ("close the terminal and go to any website", "Windows PowerShell", True),
    ("please close the terminal", "Terminal", True),
    ("close Spotify", "spotify", True),
    ("close the terminal and open Chrome", "Chrome", False),
    ("open Spotify and play jazz", "Spotify", False),
])
def test_closing_never_opens_the_same_app(goal, app, closes):
    assert _operator.closing(goal, app) is closes


def test_no_terminal_window_means_nothing_to_close(monkeypatch):
    """Consoles also run unseen (VS Code's terminal, Owen's own commands): never stop those by name."""
    from owen.skills import _apps
    monkeypatch.setattr(_apps, "find", lambda name, wins=None: [])

    def boom(*a, **k):
        raise AssertionError("must not stop processes")
    monkeypatch.setattr(system.psutil, "process_iter", boom)
    for name in ("terminal", "the terminal", "powershell", "cmd"):
        assert "nothing to close" in system.close_app(name)


def test_every_console_counts_as_the_terminal():
    from owen.skills import _apps
    wins = [_apps.Win(1, "Windows PowerShell", "powershell.exe"), _apps.Win(2, "Untitled - Notepad", "notepad.exe"),
            _apps.Win(3, "dev", "WindowsTerminal.exe")]
    assert [w.hwnd for w in _apps.find("the terminal", wins)] == [1, 3]
