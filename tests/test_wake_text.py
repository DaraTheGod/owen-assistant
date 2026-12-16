import pytest

from owen.core.app import split_wake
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
    monkeypatch.setattr(web.webbrowser, "open", opened.append)
    assert web.open_website("youtube") == "Opening YouTube."
    assert opened == []
    assert web.open_website("github") == "Opening github."
    assert opened == ["https://github.com"]
