"""Ads before a video: wait for the Skip button, press it, stay for the second ad, never skip the song."""
import pytest

from owen.llm.router import Router
from owen.skills import _ads, _operator, system


class Player:
    """A pretend player: one entry for every look: "video", "ad", "ad+skip", "banner" or "none" (no player)."""

    def __init__(self, monkeypatch, *looks: str) -> None:
        self.looks, self.n, self.now, self.done = list(looks), 0, 0.0, []
        monkeypatch.setattr(_ads, "player", lambda h: None if self.at() == "none" else object())
        monkeypatch.setattr(_ads, "showing", lambda h: self.at().startswith("ad"))
        monkeypatch.setattr(_ads, "press_skip", lambda h: self.at() == "ad+skip" and not self.done.append(self.n))
        monkeypatch.setattr(_ads, "close_banner", lambda h: self.at() == "banner" and not self.done.append("banner"))
        monkeypatch.setattr(_ads.time, "monotonic", lambda: self.now)
        monkeypatch.setattr(_ads.time, "sleep", self.sleep)

    def at(self) -> str:
        return self.looks[min(self.n, len(self.looks) - 1)]

    def sleep(self, s: float) -> None:
        self.now, self.n = self.now + s, self.n + 1

    def run(self) -> list:
        _ads.guard(lambda: 1, lambda: self.n >= len(self.looks))
        return self.done


def test_two_ads_in_front_and_one_in_the_middle(monkeypatch) -> None:
    p = Player(monkeypatch, *["video"] * 2, *["ad"] * 8, "ad+skip", *["ad"] * 6, "ad+skip", *["video"] * 500, *["ad"] * 8, "ad+skip", "video")
    assert p.run() == [10, 17, 526]


def test_an_ad_without_a_button_is_left_to_end(monkeypatch) -> None:
    assert Player(monkeypatch, *["ad"] * 30, *["video"] * 5).run() == []


def test_the_guard_waits_for_a_video_and_survives_a_closed_one(monkeypatch) -> None:
    p = Player(monkeypatch, *["none"] * 5, "ad+skip", *["none"] * 20, "video", "ad", "ad+skip")
    assert p.run() == [5, 28]


def test_a_banner_over_the_video_is_closed(monkeypatch) -> None:
    assert Player(monkeypatch, *["banner"] * 8).run() == ["banner"]


def test_the_button_is_not_pressed_again_at_once(monkeypatch) -> None:
    assert len(Player(monkeypatch, *["ad+skip"] * 3, "video").run()) == 1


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
