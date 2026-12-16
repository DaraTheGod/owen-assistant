"""Clicking/typing in other apps: real mouse clicks for list items, blocked input reported, screenshot clicks."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from owen.skills import _input, screen, ui
from owen.skills.base import Safety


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
    monkeypatch.setattr(ui.time, "sleep", lambda s: None)
    monkeypatch.setattr(screen, "_last_hwnd", 42)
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


# ---------------------------------------------------------------- type_into

def _one(monkeypatch, el):
    monkeypatch.setattr(ui, "_last", [("Search", el)])


def test_type_uses_setvalue_when_it_sticks(io, monkeypatch):
    val = SimpleNamespace(CurrentValue="")
    val.SetValue = lambda t: setattr(val, "CurrentValue", t)
    monkeypatch.setattr(ui, "_value", lambda el: val)
    _one(monkeypatch, El(ctype=50004))
    assert ui.type_into("1", "hello") == "Typed into 'Search'."
    assert io["typed"] == [] and io["clicks"] == []


def test_type_falls_back_to_click_select_all_and_keys(io, monkeypatch):
    val = SimpleNamespace(CurrentValue="")
    val.SetValue = lambda t: None                       # app ignores it
    monkeypatch.setattr(ui, "_value", lambda el: val)
    _one(monkeypatch, El(ctype=50004))
    assert ui.type_into("Search", "hello") == "Typed into 'Search'."
    assert io["clicks"] == [(120, 210, False)]
    assert io["keys"] == [("ctrl", "a")] and io["typed"] == ["hello"]


def test_type_reports_blocked_input(io, monkeypatch):
    monkeypatch.setattr(ui, "_value", lambda el: None)
    _one(monkeypatch, El(ctype=50004))
    io["ok"] = False
    assert "blocked" in ui.type_into("1", "hello").lower()


def test_type_into_focused_field(io):
    assert ui.type_into("", "hi") == "Typed into the focused field."
    assert io["typed"] == ["hi"]


# ---------------------------------------------------------------- click_at_shot

def test_click_at_scales_up_on_big_screens(io, monkeypatch):
    monkeypatch.setattr(ui, "screen_size", lambda: (1920, 1080))
    assert ui.click_at_shot(100, 200) == "Clicked at (100, 200)."
    assert io["clicks"] == [(150, 300, False)]


def test_click_at_no_scale_on_small_screens(io, monkeypatch):
    monkeypatch.setattr(ui, "screen_size", lambda: (1280, 720))
    ui.click_at_shot(100, 200, double=True)
    assert io["clicks"] == [(100, 200, True)]


def test_click_at_off_screen(io, monkeypatch):
    monkeypatch.setattr(ui, "screen_size", lambda: (1280, 720))
    assert "off the screen" in ui.click_at_shot(100, 900)
    assert io["clicks"] == []


def test_click_at_blocked(io, monkeypatch):
    monkeypatch.setattr(ui, "screen_size", lambda: (1280, 720))
    io["ok"] = False
    assert ui.click_at_shot(10, 10) == screen.BLOCKED


def test_click_at_tool_registered():
    tools = {t.name: t for t in ui.setup({})}
    t = tools["ui_click_at"]
    assert t.safety == Safety.NOTIFY
    assert "ui_click_at" in ui.TASK_TOOLS
