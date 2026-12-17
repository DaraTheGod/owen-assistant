"""Clicking in other apps: real mouse clicks for list items, blocked input reported."""
from __future__ import annotations

import pytest

from owen.skills import _input, screen


class Rect:
    def __init__(self, left: int, top: int, right: int, bottom: int) -> None:
        self.left, self.top, self.right, self.bottom = left, top, right, bottom


class El:
    def __init__(self, ctype: int = 50000, rect: Rect | None = Rect(100, 200, 140, 220)) -> None:
        self.CurrentControlType = ctype
        self._rect = rect
        self.focused = False

    @property
    def CurrentBoundingRectangle(self):
        if self._rect is None:
            raise RuntimeError("no rect")
        return self._rect

    def SetFocus(self) -> None:
        self.focused = True


class Pat:
    def __init__(self) -> None:
        self.called: list[str] = []

    def __getattr__(self, name: str):
        return lambda *a: self.called.append(name)


@pytest.fixture
def io(monkeypatch):
    log: dict = {"clicks": [], "typed": [], "keys": [], "focus": [], "ok": True}

    def click_at(x, y, double=False):
        log["clicks"].append((x, y, double))
        return log["ok"]

    def type_text(t):
        log["typed"].append(t)
        return log["ok"]

    monkeypatch.setattr(_input, "click_at", click_at)
    monkeypatch.setattr(_input, "type_text", type_text)
    monkeypatch.setattr(_input, "hotkey", lambda *k: log["keys"].append(k) or True)
    monkeypatch.setattr(_input, "focus_window", lambda h: log["focus"].append(h) or True)
    monkeypatch.setattr(_input, "target_window", lambda: 42)
    monkeypatch.setattr(screen, "_last_hwnd", 42)
    monkeypatch.setattr(_input, "clear_point", lambda hwnd, pos, rect=None: (pos, ""))
    monkeypatch.setattr(screen, "_pattern", lambda el, pid, iface: None)
    return log


# ---------------------------------------------------------------- _activate

def test_list_item_gets_a_real_click(io):
    ok, how = screen._activate(El(ctype=50007))          # ListItem
    assert (ok, how) == (True, "clicked")
    assert io["clicks"] == [(120, 210, False)]
    assert io["focus"] == [42]


def test_button_uses_invoke_first(io, monkeypatch):
    pat = Pat()
    monkeypatch.setattr(screen, "_pattern",
                        lambda el, pid, iface: pat if pid == screen.INVOKE_PATTERN_ID else None)
    ok, how = screen._activate(El(ctype=50000))           # Button
    assert (ok, how) == (True, "invoked")
    assert pat.called == ["Invoke"] and io["clicks"] == []


def test_no_pattern_falls_back_to_click(io):
    assert screen._activate(El(ctype=50000)) == (True, "clicked")


def test_blocked_click_is_reported(io):
    io["ok"] = False
    assert screen._activate(El(ctype=50007)) == (False, screen.BLOCKED)


def test_nothing_to_click(io):
    assert screen._activate(El(ctype=50000, rect=None))[0] is False
