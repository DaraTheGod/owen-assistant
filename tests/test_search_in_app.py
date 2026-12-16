"""In-app search: uses the app's own search box or shortcut, never Windows search."""
from __future__ import annotations

import pytest

from owen.llm.router import Router
from owen.skills import _input, screen, ui


class FakeEl:
    def __init__(self, ctype: int = 50004, loc: str = "edit") -> None:
        self.ctype, self.loc, self.focused = ctype, loc, False

    def SetFocus(self) -> None:
        self.focused = True


@pytest.fixture
def env(monkeypatch):
    log: list = []
    state = {"elements": [], "title": "Telegram", "proc": "telegram.exe", "shell": [False]}
    monkeypatch.setattr(ui.time, "sleep", lambda s: None)
    monkeypatch.setattr(_input, "target_window", lambda: 42)
    monkeypatch.setattr(_input, "is_shell_search", lambda h: False)
    monkeypatch.setattr(_input, "focus_window", lambda h: log.append(("focus", h)) or True)
    monkeypatch.setattr(_input, "close_shell_search",
                        lambda: state["shell"].pop(0) if state["shell"] else False)
    monkeypatch.setattr(_input, "window_title", lambda h: state["title"])
    monkeypatch.setattr(_input, "process_name", lambda h: state["proc"])
    monkeypatch.setattr(_input, "hotkey", lambda *k: log.append(("hotkey",) + k) or True)
    monkeypatch.setattr(_input, "tap", lambda k: log.append(("tap", k)) or True)
    monkeypatch.setattr(_input, "type_text", lambda t: log.append(("type", t)) or True)
    monkeypatch.setattr(_input, "click_at", lambda x, y: log.append(("click", x, y)) or True)
    monkeypatch.setattr(screen, "visible_elements", lambda: state["elements"])
    monkeypatch.setattr(screen, "centre", lambda el: (10, 20))
    monkeypatch.setattr(screen, "_control_type", lambda el: el.ctype)
    monkeypatch.setattr(screen, "prop", lambda el, name: el.loc)
    return state, log


def test_clicks_the_apps_own_search_box(env):
    state, log = env
    state["elements"] = [("Send", FakeEl(50000, "button")), ("Search", FakeEl())]
    out = ui.search_in_app("dara")
    assert ("click", 10, 20) in log
    assert log[-2:] == [("type", "dara"), ("tap", "enter")]
    assert "Search" in out and "win" not in [e[1] for e in log if e[0] == "tap"]


def test_falls_back_to_app_shortcut(env):
    state, log = env
    out = ui.search_in_app("dara")
    assert ("hotkey", "ctrl", "k") in log and "ctrl+k" in out


@pytest.mark.parametrize("title,proc,keys", [
    ("lofi - YouTube - Google Chrome", "chrome.exe", ("tap", "/")),
    ("Downloads", "explorer.exe", ("hotkey", "ctrl", "e")),
    ("Notepad", "notepad.exe", ("hotkey", "ctrl", "f")),
])
def test_shortcut_per_app(env, title, proc, keys):
    state, log = env
    state["title"], state["proc"] = title, proc
    ui.search_in_app("x")
    assert keys in log


def test_refuses_to_type_if_windows_search_pops_up(env):
    state, log = env
    state["shell"] = [False, True]          # fine at start, pops up after the shortcut
    out = ui.search_in_app("dara")
    assert "Windows search" in out and not any(e[0] == "type" for e in log)


def test_no_app_in_front(env, monkeypatch):
    monkeypatch.setattr(_input, "target_window", lambda: 0)
    assert "no app" in ui.search_in_app("x").lower()


def test_empty_query_asks():
    assert ui.search_in_app("  ").endswith("?")


def test_is_shell_search(monkeypatch):
    monkeypatch.setattr(_input, "process_name", lambda h: "searchhost.exe")
    assert _input.is_shell_search(1)
    monkeypatch.setattr(_input, "process_name", lambda h: "telegram.exe")
    monkeypatch.setattr(_input, "window_class", lambda h: "Qt5QWindowIcon")
    monkeypatch.setattr(_input, "window_title", lambda h: "Telegram")
    assert not _input.is_shell_search(1)


def test_press_key_refuses_when_start_menu_in_front(monkeypatch):
    monkeypatch.setattr(_input, "close_shell_search", lambda: True)
    sent: list = []
    monkeypatch.setattr(_input, "hotkey", lambda *k: sent.append(k) or True)
    monkeypatch.setattr(_input, "tap", lambda k: sent.append(k) or True)
    out = screen.press_key("ctrl+f")
    assert "Start" in out and not sent


def test_router_search_here():
    m = Router().match("search for dara here")
    assert m and m.tool == "search_in_app" and m.args == {"query": "dara"}
    m = Router().match("search lofi on youtube")
    assert m and m.tool == "play_on_youtube"


def test_task_agent_has_search_tool():
    assert "search_in_app" in ui.TASK_TOOLS and "Windows key" in ui.TASK_PROMPT
