"""Windows: an open app is brought up, not opened twice; "the browser" is not the YouTube app; halves, quarters, swapping."""
from __future__ import annotations

import pytest

from owen.llm.router import Router
from owen.skills import _apps, _layout, laptop, system

R = Router()


def m(text):  # noqa: ANN001, ANN201
    got = R.match(text)
    return (got.tool, got.args) if got else None


# ---------------------------------------------------------------- what the user says
@pytest.mark.parametrize("said,want", [
    ("minimize", ("window", {"action": "minimize"})),
    ("minimize it", ("window", {"action": "minimize"})),
    ("minimize spotify", ("window", {"action": "minimize", "app": "spotify"})),
    ("hide the telegram window", ("window", {"action": "minimize", "app": "telegram"})),
    ("maximize vs code", ("window", {"action": "maximize", "app": "vs code"})),
    ("restore chrome", ("window", {"action": "restore", "app": "chrome"})),
    ("make youtube full screen", ("window", {"action": "maximize", "app": "youtube"})),
    ("full screen", ("window", {"action": "maximize"})),
    ("put spotify on the left", ("window", {"action": "the left", "app": "spotify"})),
    ("move chrome to the top right corner", ("window", {"action": "the top right corner", "app": "chrome"})),
    ("snap it to the right side of the screen", ("window", {"action": "the right side of the screen"})),
    ("put telegram in the buttom left", ("window", {"action": "the buttom left", "app": "telegram"})),
    ("Owen, swap the windows.", ("swap_windows", {})),
    ("switch left and right", ("swap_windows", {})),
    ("switch the positions", ("swap_windows", {})),
    ("swap spotify and chrome", ("swap_windows", {"first": "spotify", "second": "chrome"})),
    ("put spotify and vs code side by side", ("arrange_windows", {"apps": ["spotify", "vs code"]})),
    ("split the screen between chrome and telegram", ("arrange_windows", {"apps": ["chrome", "telegram"]})),
    ("put youtube on the left and vs code on the right", ("arrange_windows", {"apps": ["youtube", "vs code"], "places": ["left", "right"]})),
    ("put spotify, chrome, telegram and paint in the four corners",
     ("arrange_windows", {"apps": ["spotify", "chrome", "telegram", "paint"]})),
    ("show me chrome and spotify side by side", ("arrange_windows", {"apps": ["chrome", "spotify"]})),
])
def test_window_words(said, want):
    assert m(said) == want


def test_other_words_are_left_alone():
    assert m("make the video full screen") is None                 # the player's own full screen: the agent
    assert m("switch to chrome") != ("swap_windows", {})
    assert m("open spotify and chrome together") is None           # two things: the agent
    assert m("open the youtube app") == ("open_app", {"name": "youtube app"})


@pytest.mark.parametrize("words,spot", [
    ("the left", "left"), ("right half", "right"), ("upper left corner", "top-left"), ("left top", "top-left"),
    ("the buttom right", "bottom-right"), ("lower left", "bottom-left"), ("top", "top"), ("middle", "center"),
    ("full screen", "full"), ("nowhere", None),
])
def test_spots(words, spot):
    assert _layout.spot(words) == spot


def test_layouts_for_two_to_four():
    assert _layout.LAYOUTS[2] == ["left", "right"] and len(set(_layout.LAYOUTS[4])) == 4


# ---------------------------------------------------------------- which window is the app
WINS = [
    _apps.Win(1, "YouTube", "chrome.exe"),                                   # the installed YouTube app
    _apps.Win(2, "lofi beats - YouTube - Google Chrome", "chrome.exe"),     # YouTube in a browser tab
    _apps.Win(3, "Gmail - Google Chrome", "chrome.exe"),
    _apps.Win(4, "telegram.py - myjarvis - Visual Studio Code", "code.exe"),
    _apps.Win(5, "Telegram", "telegram.exe"),
    _apps.Win(6, "Calculator", "applicationframehost.exe"),
    _apps.Win(7, "Artist - Song", "spotify.exe"),
]


def names(found):  # noqa: ANN001, ANN201
    return [w.hwnd for w in found]


def test_the_app_not_the_tab():
    assert names(_apps.find("youtube", WINS)) == [1]
    assert names(_apps.find("the YouTube app", WINS)) == [1]


def test_the_browser_is_only_browser_windows():
    assert names(_apps.find("the browser", WINS)) == [2, 3]
    assert names(_apps.find("chrome", WINS)) == [2, 3]


def test_by_process_and_never_by_a_file_name():
    assert names(_apps.find("telegram", WINS)) == [5]                  # not VS Code with telegram.py open
    assert names(_apps.find("vs code", WINS)) == [4]
    assert names(_apps.find("spotify", WINS)) == [7]
    assert names(_apps.find("calculator", WINS)) == [6]                # a Store app: by its title
    assert _apps.find("photoshop", WINS) == []


def test_labels():
    assert [_apps.label(w) for w in WINS] == ["YouTube", "Chrome", "Chrome", "VS Code", "Telegram", "Calculator", "Spotify"]


# ---------------------------------------------------------------- open / close
@pytest.fixture
def screen(monkeypatch):
    s = {"wins": list(WINS), "focused": [], "launched": [], "closed_tabs": [], "posted": []}
    monkeypatch.setattr(_apps, "open_windows", lambda: s["wins"])
    monkeypatch.setattr(system._input, "focus_window", lambda h: s["focused"].append(h) or True)
    monkeypatch.setattr(system, "_launch_app", lambda n: s["launched"].append(n) or f"Opening {n}.")
    monkeypatch.setattr(_apps, "close_site_tabs", lambda site: s["closed_tabs"].append(site) or 1)
    return s


def test_open_an_open_app_brings_it_up(screen):
    assert system.open_app("Telegram") == "Telegram is already open; it's in front now."
    assert screen["focused"] == [5] and screen["launched"] == []


def test_the_youtube_app_instead_of_the_tab(screen):
    said = system.open_app("the YouTube app")
    assert screen["launched"] == [] and screen["focused"][0] == 1 and screen["closed_tabs"] == ["youtube"]
    assert "closed the YouTube tab" in said


def test_starting_the_app_closes_the_tab_too(screen):
    screen["wins"] = [w for w in WINS if w.hwnd != 1]
    assert system.open_app("YouTube app").startswith("Opening YouTube.")
    assert screen["launched"] == ["YouTube"] and screen["closed_tabs"] == ["youtube"]


def test_an_ordinary_app_closes_no_tabs(screen):
    screen["wins"] = []
    system.open_app("Paint")
    assert screen["closed_tabs"] == []


def test_closing_the_browser_leaves_the_youtube_app(screen, monkeypatch):
    import ctypes
    posted = []

    class User32:
        def PostMessageW(self, h, msg, a, b):  # noqa: N802
            posted.append(h)
            screen["wins"] = [w for w in screen["wins"] if w.hwnd != h]

        def IsWindowVisible(self, h):  # noqa: N802
            return any(w.hwnd == h for w in screen["wins"])

    monkeypatch.setattr(ctypes, "windll", type("W", (), {"user32": User32()})(), raising=False)
    monkeypatch.setattr(system.psutil, "process_iter", lambda *a: pytest.fail("no process is stopped"))
    assert system.close_app("the browser") == "Closed Chrome."
    assert posted == [2, 3] and [w.hwnd for w in screen["wins"] if w.process == "chrome.exe"] == [1]
    assert system.close_app("chrome") == "There is no browser window open."


# ---------------------------------------------------------------- the tools
def test_arrange_names_where_each_went(monkeypatch):
    placed = {}
    monkeypatch.setattr(laptop, "_window_of", lambda a: ({"spotify": 7, "vs code": 4}[a], {"spotify": "Spotify", "vs code": "VS Code"}[a]))
    monkeypatch.setattr(_layout, "place", lambda h, s: placed.__setitem__(h, s))
    monkeypatch.setattr(laptop._input, "focus_window", lambda h: True)
    assert laptop.arrange_windows(["spotify", "vs code"]) == "Spotify on the left and VS Code on the right."
    assert placed == {7: "left", 4: "right"}
    laptop.arrange_windows(["spotify", "vs code"], ["bottom right", "top left"])
    assert placed == {7: "bottom-right", 4: "top-left"}


def test_window_tool_words(monkeypatch):
    done = []
    monkeypatch.setattr(laptop, "_window_of", lambda a: (9, "Paint"))
    monkeypatch.setattr(_layout, "place", lambda h, s: done.append(("place", s)))
    monkeypatch.setattr(_layout, "show", lambda h, s: done.append(("show", s)))
    monkeypatch.setattr(laptop._input, "focus_window", lambda h: True)
    assert laptop.window("the top left corner", "paint") == "Paint is on the top left."
    assert laptop.window("full_screen", "paint") == "Paint is full screen."
    assert laptop.window("minimize") == "Paint is minimized."
    assert laptop.window("upside down").startswith("I can minimize")
    assert done == [("place", "top-left"), ("show", "maximize"), ("show", "minimize")]
