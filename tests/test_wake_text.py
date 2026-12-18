import pytest

from owen.core.app import looks_like_command, split_wake, starts_media, strip_greeting
from owen.llm.router import clean


@pytest.mark.parametrize("heard, rest", [
    ("Hey, Owen. Open Telegram.", "Open Telegram."),
    ("Owen, open YouTube", "open YouTube"),
    ("Owen.", ""),
    ("okay owen what time is it", "what time is it"),
    ("Open YouTube.", None),
    ("I owe nothing", None),
    ("Oh, when, play some music.", "play some music."),
    ("Owen's open Spotify", "open Spotify"),
    ("Hey Owan, mute", "mute"),
    ("Okay so Owen, what's the weather", "what's the weather"),
    ("Rowan open Telegram", "open Telegram"),
    ("I know when to stop", None),
    ("Please open Chrome now", None),
    ("Open, please open YouTube.", "please open YouTube."),
    ("Hey open. Play some music", "Play some music"),
    ("Ewan, pause", "pause"),
    ("Oh wen open Spotify", "open Spotify"),
    ("I opened the door.", None),
])
def test_split_wake(heard: str, rest: str | None) -> None:
    assert split_wake(heard) == rest


@pytest.mark.parametrize("heard, want", [
    ("Hey, Owen. Open Telegram.", "open telegram"),
    (" Open YouTube.", "open youtube"),
    ("Open telegram!", "open telegram"),
    ("Can you open YouTube for me please?", "open youtube"),
])
def test_clean_whisper_text(heard: str, want: str) -> None:
    assert clean(heard) == want


def test_open_website_prefers_installed_app(monkeypatch: pytest.MonkeyPatch) -> None:
    from owen.skills import system, web
    opened: list[str] = []
    monkeypatch.setattr(system, "open_installed_app", lambda n: "YouTube" if n == "youtube" else None)
    monkeypatch.setattr(web, "open_in_chrome", lambda url, new_window=False: opened.append(url))
    monkeypatch.setattr(web._win, "find_window", lambda part, wins=None: None)
    from owen.skills import _apps
    monkeypatch.setattr(_apps, "open_windows", lambda: [])           # the real laptop may have YouTube open
    assert web.open_website("youtube") == "Opening YouTube."
    assert opened == []
    assert web.open_website("github") == "Opening github."
    assert opened == ["https://github.com"]


def test_strip_greeting() -> None:
    assert strip_greeting("Hey, open YouTube") == "open YouTube"
    assert strip_greeting("open YouTube") == "open YouTube"


@pytest.mark.parametrize("tools, want", [
    ([("play_on_youtube", {"query": "lofi"})], True),
    ([("media", {"action": "play"})], True),
    ([("media", {"action": "pause"})], False),
    ([("open_website", {"site": "youtube"})], True),
    ([("open_app", {"name": "spotify"})], True),
    ([("open_app", {"name": "telegram"})], False),
    ([], False),
])
def test_starts_media(tools: list, want: bool) -> None:
    assert starts_media(tools) is want


@pytest.mark.parametrize("heard, want", [
    ("Pause", True),
    ("Owen, what is this song", True),
    ("Next song please", True),
    ("Basic cloud is no longer enough for AI growth", False),
    ("Subscribe to my channel for more videos", False),
    ("", False),
])
def test_looks_like_command(heard: str, want: bool) -> None:
    assert looks_like_command(heard) is want


@pytest.mark.parametrize("heard, want", [
    ("now play any remix song", True),
    ("So can you scroll down a bit?", True),
    ("Okay so, open Telegram", True),
    ("Let me check closely.", False),
    ("Basic cloud is no longer enough for AI growth", False),
])
def test_looks_like_command_fillers(heard: str, want: bool) -> None:
    assert looks_like_command(heard) is want


def test_strip_greeting_fillers() -> None:
    assert strip_greeting("Okay so now, play music") == "play music"


def test_router_play_song() -> None:
    from owen.llm.router import Router
    r = Router()
    m = r.match("play any remix song")
    assert m is not None and m.tool == "play_on_youtube" and "remix" in m.args["query"]
    assert r.match("play the music").tool == "media"
    assert r.match("play").tool == "media"
