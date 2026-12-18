"""Windows search is never typed into; searching inside apps goes to the operator loop."""
from __future__ import annotations

from owen.llm.router import Router
from owen.skills import _input, screen, ui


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
    assert m and m.tool == "search_youtube" and m.args == {"query": "lofi"}
    assert Router().match("search youtube for lofi beats").args == {"query": "lofi beats"}
    for vague in ("play any song", "play some music", "play a song on youtube"):      # the agent chooses one the user likes
        m = Router().match(vague)
        assert m is None or m.tool == "media"
    assert Router().match("play any remix song").tool == "play_on_youtube"


async def test_search_in_app_uses_the_operator(monkeypatch):
    goals: list[str] = []

    async def fake(context, goal):
        goals.append(goal)
        return "ok"
    monkeypatch.setattr(ui, "run_task", fake)
    monkeypatch.setattr(ui._input, "target_window", lambda: 0)     # never the real window in front (it may be YouTube)
    t = next(t for t in ui.setup({}) if t.name == "search_in_app")
    assert await t.run({"query": "Cambodia"}) == "ok" and "Cambodia" in goals[0]
    assert (await t.run({"query": " "})).endswith("?") and len(goals) == 1
