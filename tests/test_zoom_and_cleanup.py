"""Zoom by voice, closing only its own windows, and taking over when the screen work is stuck."""
import pytest

from owen.llm.router import Match, Router
from owen.skills import _worker, planner, ui, zoom
from owen.skills.base import ToolRegistry
from tests.conftest import FakeLLM


@pytest.mark.parametrize("text, args", [
    ("zoom in", {"direction": "in"}), ("Zoom out a lot.", {"direction": "out", "amount": "a lot"}),
    ("zoom the screen in", {"direction": "in", "target": "screen"}), ("reset the zoom", {"direction": "reset"})])
def test_zoom_phrases(text: str, args: dict) -> None:
    assert Router().match(text) == Match("zoom", args)


def test_zoom_turns_the_wheel(monkeypatch) -> None:
    turns: list[int] = []
    for name, fn in {"target_window": lambda: 1, "focus_window": lambda h: True, "centre_of": lambda h: (5, 5), "move_to": lambda x, y: None,
                     "clear_point": lambda h, p: (p, ""), "ctrl_wheel": lambda n: turns.append(n) or True}.items():
        monkeypatch.setattr(zoom._input, name, fn)
    monkeypatch.setattr(zoom.time, "sleep", lambda s: None)
    assert zoom.zoom("out", "a lot") == "Zoomed out." and turns == [-1] * 5


def test_closes_what_it_opened_and_keeps_the_result(monkeypatch) -> None:
    import ctypes
    closed: list[int] = []
    monkeypatch.setattr(ctypes.windll.user32, "PostMessageW", lambda h, *a: closed.append(h.value), raising=False)
    w = _worker.Worker({"llm": FakeLLM(), "tools": ToolRegistry()}, "x")
    now = [(1, "My own notes - Word")]
    monkeypatch.setattr(_worker, "_windows", lambda: list(now))
    w._notice()                                   # nothing opened yet: the user's windows are never ours
    w.opening = (_worker.time.monotonic(), {1})
    now += [(2, "Search - Chrome"), (3, "Budget.xlsx - Excel")]
    w._tidy(["Budget.xlsx"])
    assert closed == [2]


def test_closes_the_tabs_it_opened_in_the_users_browser(monkeypatch) -> None:
    import ctypes
    closed: list = []
    monkeypatch.setattr(ctypes.windll.user32, "PostMessageW", lambda h, *a: closed.append(h.value), raising=False)
    monkeypatch.setattr(_worker, "_windows", lambda: [(9, "Mail - Google Chrome")])
    tabs = {(9, (1,)): "Mail", (9, (2,)): "Docs"}       # the user's own tabs
    monkeypatch.setattr(_worker, "_tabs", lambda: dict(tabs))
    monkeypatch.setattr(_worker, "_close_tab", lambda key: closed.append(key) or tabs.pop(key) is not None)
    w = _worker.Worker({"llm": FakeLLM(), "tools": ToolRegistry()}, "x")
    before = dict(tabs)
    tabs[(9, (3,))] = "Loading..."
    w._new_tabs(before, wait=0)
    tabs[(9, (3,))] = "Cambodia news - Search"          # its name as the page settled
    tabs[(9, (4,))] = "Weather"                          # opened by a later step
    w._new_tabs({k: v for k, v in tabs.items() if k != (9, (4,))}, wait=0)
    assert w.my_tabs == {(9, (3,)): "Cambodia news - Search", (9, (4,)): "Weather"}
    w._tidy(["Weather"])                                 # kept: it is the answer
    assert closed == [(9, (3,))] and set(tabs) == {(9, (1,)), (9, (2,)), (9, (4,))}


def test_tabs_in_a_window_it_opened_close_with_the_window(monkeypatch) -> None:
    import ctypes
    closed: list = []
    monkeypatch.setattr(ctypes.windll.user32, "PostMessageW", lambda h, *a: closed.append(h.value), raising=False)
    now: list = []
    monkeypatch.setattr(_worker, "_windows", lambda: list(now))
    monkeypatch.setattr(_worker, "_tabs", lambda: {(5, (1,)): "Search"} if now else {})
    monkeypatch.setattr(_worker, "_close_tab", lambda key: closed.append(key) or True)
    w = _worker.Worker({"llm": FakeLLM(), "tools": ToolRegistry()}, "x")
    w.opening = (_worker.time.monotonic(), set())
    w._new_tabs(_worker._tabs(), wait=0)                 # no browser was open before: nothing to track
    now.append((5, "Search - Google Chrome"))
    w._notice()
    w._tidy([])
    assert w.my_tabs == {} and closed == [5]


async def test_stuck_on_screen_hands_over_to_the_whole_agent(monkeypatch) -> None:
    async def stuck(context, goal):
        return "I'm stuck: clicked 'x' isn't changing anything."

    async def takes_over(context, goal, about=""):
        return f"Found another way. ({about[:15]})"
    monkeypatch.setattr(ui, "run_task", stuck)
    monkeypatch.setattr(planner, "run_task", takes_over)
    ctx: dict = {"llm": FakeLLM(), "tools": ToolRegistry()}
    t = next(t for t in ui.setup(ctx) if t.name == "computer_task")
    assert (await t.run({"goal": "do it"})).startswith("Found another way.")
    planner.IN_TASK.set(True)                     # the agent itself gets the plain truth, not itself again
    assert (await t.run({"goal": "do it"})).startswith("I'm stuck")
