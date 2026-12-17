"""Ads before a video: wait for the Skip button, press it, stay for the second ad, never skip the song."""
import pytest

from owen.llm.router import Router
from owen.skills import _ads, _operator, system


@pytest.fixture
def player(monkeypatch):
    """A pretend player: each entry is (ad running, skip button there) for one look; the last one stays."""
    state = {"looks": [], "n": 0, "pressed": 0, "now": 0.0}

    def at():
        return state["looks"][min(state["n"], len(state["looks"]) - 1)]

    def press(hwnd):
        if at()[1]:
            state["pressed"] += 1
        return at()[1]

    def sleep(s):
        state["now"] += s
        state["n"] += 1
    monkeypatch.setattr(_ads, "showing", lambda hwnd: at()[0])
    monkeypatch.setattr(_ads, "press_skip", press)
    monkeypatch.setattr(_ads.time, "monotonic", lambda: state["now"])
    monkeypatch.setattr(_ads.time, "sleep", sleep)
    return state


def test_waits_for_the_button_and_stays_for_the_second_ad(player) -> None:
    player["looks"] = [(False, False)] * 3 + [(True, False)] * 6 + [(True, True), (False, False), (False, False),
                                                                  (True, False), (True, True), (False, False)]
    assert _ads.wait_out(lambda: 1) == "skipped"
    assert player["pressed"] == 2


def test_an_ad_without_a_button_plays_to_its_end(player) -> None:
    player["looks"] = [(True, False)] * 20 + [(False, False)]
    assert _ads.wait_out(lambda: 1) == "ended"


def test_no_ad_gives_up_quickly(player) -> None:
    player["looks"] = [(False, False)]
    assert _ads.wait_out(lambda: 1) == "none"
    assert player["now"] < 15


@pytest.mark.parametrize("text", ["skip the ad", "Skip this ad.", "skip ads", "close the ad"])
def test_asking_to_skip(text: str) -> None:
    m = Router().match(text)
    assert m and m.tool == "skip_ad"


def test_skip_during_an_ad_never_jumps_to_the_next_song(monkeypatch) -> None:
    keys: list[str] = []
    monkeypatch.setattr(system._input, "tap", keys.append)
    monkeypatch.setattr(_ads, "video_window", lambda: 1)
    monkeypatch.setattr(_ads, "watch", lambda *a, **k: None)
    monkeypatch.setattr(_ads, "press_skip", lambda h: False)
    monkeypatch.setattr(_ads, "showing", lambda h: True)
    assert "as soon as" in system.media("next") and keys == []
    monkeypatch.setattr(_ads, "showing", lambda h: False)
    system.media("next")
    assert keys == ["next"]


def test_screen_control_is_told_about_the_ad() -> None:
    assert "AN AD IS PLAYING" in _operator.View(1, "Song - YouTube", "chrome.exe", ad=True).describe()
    assert "AN AD" not in _operator.View(1, "Song - YouTube", "chrome.exe").describe()
