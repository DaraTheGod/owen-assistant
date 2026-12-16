"""Phase 4: screen control, Telegram, email drafts, Spotify, window reuse."""
from __future__ import annotations

import pytest

from owen.core.app import split_wake
from owen.core.safety import Safety
from owen.llm.router import Router
from owen.skills import _win, mail, screen, telegram, web

R = Router()


# ---------- router fast paths ----------

@pytest.mark.parametrize("text, tool, args", [
    ("scroll down", "scroll", {"direction": "down"}),
    ("press enter", "press_key", {"key": "enter"}),
    ("press ctrl plus f", "press_key", {"key": "ctrl plus f"}),
    ("click on Despacito", "click_on_screen", {"name": "despacito"}),
    ("open my telegram chat with John", "open_telegram_chat", {"contact": "john"}),
    ("play despacito on spotify", "play_on_spotify", {"query": "despacito"}),
    ("write an email to dara@example.com about the meeting", "draft_email",
     {"to": "dara@example.com", "subject": "the meeting"}),
])
def test_router_phase4(text: str, tool: str, args: dict) -> None:
    m = R.match(text)
    assert m is not None and m.tool == tool
    for k, v in args.items():
        assert str(m.args[k]).lower() == v


def test_telegram_message_keeps_case() -> None:
    m = R.match("send John a message on telegram saying I'll be late")
    assert m is not None and m.tool == "send_telegram"
    assert m.args["message"] == "I'll be late"


@pytest.mark.parametrize("text", [
    "press play",
    "select the second one",
    "click the first result",
    "write an email to my boss",
])
def test_router_leaves_vague_to_agent(text: str) -> None:
    assert R.match(text) is None


# ---------- safety levels ----------

def _tools(mod) -> dict:
    return {t.name: t for t in mod.setup({})}


def test_safety_levels() -> None:
    tg = _tools(telegram)
    assert tg["send_telegram"].safety is Safety.CONFIRM
    assert tg["open_telegram_chat"].safety is Safety.NOTIFY
    assert _tools(mail)["draft_email"].safety is Safety.NOTIFY


def test_telegram_log_hides_message() -> None:
    t = _tools(telegram)["send_telegram"]
    args = {"contact": "John", "message": "secret plans"}
    assert "secret plans" in t.summary(args)          # read aloud before "yes"
    assert "secret" not in t.log_summary(args)       # never written to actions.log


# ---------- wake word mishearings ----------

@pytest.mark.parametrize("heard, rest", [
    ("Omen.", ""),
    ("I win, play music", "play music"),
    ("when is the match", None),
])
def test_wake_aliases(heard: str, rest: str | None) -> None:
    assert split_wake(heard) == rest


# ---------- window reuse ----------

WINS = [
    (1, "router.py - myjarvis - Visual Studio Code"),
    (2, "Owen"),
    (3, "Lofi beats - YouTube - Google Chrome"),
    (4, "Telegram (12)"),
]


def test_page_title_and_find_window() -> None:
    assert _win.page_title("Lofi beats - YouTube - Google Chrome") == "lofi beats - youtube"
    assert _win.find_window("youtube", WINS) == WINS[2]
    assert _win.find_window("telegram", WINS) == WINS[3]
    assert _win.find_window("myjarvis", WINS) is None   # editor windows are skipped
    assert _win.find_window("owen", WINS) is None       # never focus Owen itself


def test_open_website_reuses_window(monkeypatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(_win, "find_window", lambda part, wins=None: (3, "Lofi - YouTube - Google Chrome"))
    monkeypatch.setattr(_win, "focus", lambda h: True)
    monkeypatch.setattr(web, "open_in_chrome", lambda url, new_window=False: opened.append(url))
    assert web.open_website("youtube").startswith("Switching to")
    assert opened == []
    assert web.open_website("youtube", new=True).endswith("in a new tab.")
    assert len(opened) == 1


# ---------- screen ----------

class FakeInput:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def wheel(self, n: int) -> None:
        self.calls.append(("wheel", n))

    def smooth_wheel(self, n: int, seconds=None) -> bool:
        self.calls.append(("wheel", n))
        return True

    def tap(self, key: str, times: int = 1) -> None:
        self.calls.append(("tap", key))

    def hotkey(self, *keys: str) -> None:
        self.calls.append(("hotkey", keys))

    def close_shell_search(self) -> bool:
        return False

    def type_text(self, text: str) -> None:
        self.calls.append(("type", text))

    def vk_for(self, name: str):
        return {"ctrl": 1, "f": 2, "enter": 3, "page down": 4, "page": None, "down": 5}.get(name)


@pytest.fixture
def fake_input(monkeypatch) -> FakeInput:
    f = FakeInput()
    monkeypatch.setattr(screen, "_input", f)
    monkeypatch.setattr(telegram, "_input", f)
    monkeypatch.setattr(telegram.time, "sleep", lambda s: None)
    return f


def test_scroll(fake_input: FakeInput) -> None:
    assert screen.scroll("down", "a lot").startswith("Scrolled")
    assert screen.scroll("up", 3).startswith("Scrolled")
    assert fake_input.calls == [("wheel", -15), ("wheel", 3)]


def test_smooth_steps_are_small_and_exact() -> None:
    from owen.skills import _input as real_input
    for n in (1, 5, -15):
        steps = real_input.smooth_steps(n)
        assert sum(steps) == n * 120
        assert len(steps) >= 4
        assert all(abs(d) < 120 for d in steps)
        assert all((d > 0) == (n > 0) for d in steps)
    assert screen.scroll("sideways") == "I can scroll up or down."


def test_press_key(fake_input: FakeInput) -> None:
    assert screen.parse_keys("ctrl plus f") == ["ctrl", "f"]
    assert screen.parse_keys("page down") == ["page down"]
    with pytest.raises(KeyError):
        screen.parse_keys("banana")
    screen.press_key("ctrl+f")
    assert ("hotkey", ("ctrl", "f")) in fake_input.calls
    assert screen.press_key("banana").startswith("I don't know the key")


def test_pick_element() -> None:
    names = ["Home", "Despacito - Luis Fonsi", "Search"]
    assert screen.pick_element("despacito", names) == 1
    assert screen.pick_element("zzzz qqq", names) is None


# ---------- telegram ----------

def test_telegram_send(fake_input: FakeInput, monkeypatch) -> None:
    monkeypatch.setattr(telegram, "bring_up", lambda: True)
    assert telegram.send("John", "") == "What should the message say?"
    assert telegram.send("John", "I'll be late") == "Sent to John on Telegram."
    assert ("type", "John") in fake_input.calls and ("type", "I'll be late") in fake_input.calls
    assert fake_input.calls[-1] == ("tap", "enter")


def test_telegram_not_installed(fake_input: FakeInput, monkeypatch) -> None:
    monkeypatch.setattr(telegram, "bring_up", lambda: False)
    assert "couldn't open Telegram" in telegram.send("John", "hi")
    assert not any(c[0] == "type" for c in fake_input.calls)


# ---------- email + spotify ----------

def test_compose_urls() -> None:
    g = mail.compose_url("gmail", "a@b.com", "Hi there", "Line 1")
    assert g.startswith("https://mail.google.com/") and "to=a%40b.com" in g and "su=Hi%20there" in g
    o = mail.compose_url("hotmail", "a@b.com", "Hi")
    assert o.startswith("https://outlook.live.com/") and "subject=Hi" in o


def test_spotify(monkeypatch) -> None:
    from owen.skills import system
    launched: list[str] = []
    monkeypatch.setattr(system, "launch", lambda uri: launched.append(uri))
    assert web.play_on_spotify("despacito").startswith("Searching Spotify")
    assert launched == ["spotify:search:despacito"]

    def boom(uri):
        raise OSError

    opened: list[str] = []
    monkeypatch.setattr(system, "launch", boom)
    monkeypatch.setattr(web, "open_in_chrome", lambda url, new_window=False: opened.append(url))
    assert "web player" in web.play_on_spotify("despacito")
    assert opened and "open.spotify.com" in opened[0]
    assert web.play_on_spotify("") == "What should I play on Spotify?"
