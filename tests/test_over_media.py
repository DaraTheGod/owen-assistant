"""Music and videos: hear the name over them, pause, listen, and let them go on."""
import numpy as np
import pytest

from owen.core.app import decides_sound
from owen.skills import _player, system
from owen.voice import over_media


class Mic:
    def __init__(self, frames: int) -> None:
        self.left = frames

    def read(self, timeout: float = 0.5):
        self.left -= 1
        return np.full(1280, 1500, dtype=np.int16) if self.left > 0 else np.zeros(1280, dtype=np.int16)


class Ears:
    """Reads the video's words, until the user says the name."""
    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)

    def quick(self, audio, hint: str = "") -> str:
        return self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(over_media, "EVERY_S", 0.0)


def test_the_name_pauses_the_video_at_once() -> None:
    done: list[str] = []
    audio = over_media.wait_for_name(Mic(60), Ears("and the winner is", "is Owen, next", "x"), lambda: done.append("paused"),
                                     cancel=lambda: False, still_on=lambda: True)
    assert done == ["paused"] and audio is not None and len(audio) > 16000


def test_a_video_without_the_name_changes_nothing() -> None:
    mic = Mic(200)
    done: list[str] = []
    assert over_media.wait_for_name(mic, Ears("now when he was owen money", "he owns it"), lambda: done.append("paused"),
                                    cancel=lambda: mic.left < 0, still_on=lambda: True) is None
    assert done == []


def test_a_word_that_sounds_like_the_name_is_read_twice() -> None:
    class Hinted(Ears):
        def quick(self, audio, hint: str = "") -> str:
            return "Owen was owing money" if hint else "owing money, a farmer"
    mic, done = Mic(200), []
    over_media.wait_for_name(mic, Hinted(""), lambda: done.append("paused"), cancel=lambda: mic.left < 0, still_on=lambda: True)
    assert done == []


def test_only_the_words_after_the_name_count() -> None:
    assert over_media.after_name("and then he left. Hey Owen, next song.") == "next song."
    assert over_media.after_name("Owen.") == "" and over_media.after_name("when he owned it") is None


def test_sound_comes_back_unless_the_user_decided(monkeypatch) -> None:
    back: list = []
    monkeypatch.setattr(_player, "pause", lambda: ["Spotify"])
    monkeypatch.setattr(_player, "resume", lambda who: back.append(who) or True)
    h = _player.Hush()
    h.quiet()
    assert h.back() and back == [["Spotify"]] and not h.back()        # once
    h.quiet()
    h.forget()
    assert not h.back() and len(back) == 1
    assert decides_sound([("media", {"action": "pause"})]) and decides_sound([("play_on_youtube", {"query": "x"})])
    assert not decides_sound([("volume", {"action": "up"}), ("media", {"action": "next"})])


def test_pause_never_starts_a_paused_player(monkeypatch) -> None:
    asked, keys = [], []
    monkeypatch.setattr(system._input, "tap", keys.append)
    monkeypatch.setattr(system._ads, "video_window", lambda: 0)
    monkeypatch.setattr(_player, "control", lambda a: asked.append(a) or True)
    for a in ("pause", "play", "next"):
        system.media(a)
    assert asked == ["pause", "play", "next"] and keys == []          # a play/pause key could have done the opposite
