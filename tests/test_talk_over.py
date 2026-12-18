"""Owen is not cut off by music, a video or his own echo; the user still is heard. No mic, speakers or network."""
from __future__ import annotations

import time

import numpy as np

from owen.voice import interrupt
from owen.voice.aec import RATE, BargeIn
from owen.voice.audio import FRAME
from owen.voice.loopback import Played
from tests.test_voice_turns import talk


def room(x: np.ndarray, gain: float) -> np.ndarray:
    """What the laptop's mic hears of its speakers: 120 ms later, with a few reflections."""
    h = np.zeros(2400, dtype=np.float32)
    h[[1920, 2050, 2300]] = [1.0, 0.4, 0.2]
    y = np.convolve(x, h)[:len(x)]
    return y * gain / (np.sqrt(np.mean(y ** 2)) + 1e-9)


def replay(barge: BargeIn, played: Played, music: np.ndarray, mic: np.ndarray, sentence: float = 4.0) -> list[float]:
    """Owen speaks in 4 s sentences while `music` plays; returns where barge-in fired (seconds)."""
    fired, stopped, nxt, j = [], False, 0.0, 0
    for i in range(0, len(mic) - FRAME, FRAME):
        t = 10.0 + i / RATE
        while j < len(music) and 10.0 + j / RATE <= t + 0.08:      # the loopback runs a little ahead of the mic
            played.put(10.0 + j / RATE, music[j:j + 160])
            j += 160
        if i / RATE >= nxt:
            barge.reset()
            barge.ref.begin(np.zeros(5 * RATE, np.float32), RATE, t)
            nxt, stopped = i / RATE + sentence, False
        if not stopped and barge.feed(mic[i:i + FRAME], t):
            fired.append(i / RATE)
            stopped = True
    return fired


def setup(seconds: float = 16.0, user_at: float | None = None):  # noqa: ANN202
    music = talk(seconds, 0.2, 7)                                   # loud enough to fill the room
    mic = room(music, 0.08) + np.random.default_rng(1).normal(0, 0.002, len(music)).astype(np.float32)
    if user_at is not None:
        mic[int(user_at * RATE):int((user_at + 2) * RATE)] += talk(2, 0.05, 9)
    played = Played()
    played.device = "speakers"
    return music, mic, played


def test_music_alone_never_cuts_owen_off():
    music, mic, played = setup()
    assert replay(BargeIn(0.01, played=played), played, music, mic) == []


def test_without_the_speakers_sound_music_did_cut_him_off():
    music, mic, _ = setup()
    played = Played()                                               # no loopback: only Owen's voice is known
    assert replay(BargeIn(0.01, played=played), played, music, mic)


def test_the_user_is_still_heard_over_music():
    music, mic, played = setup(user_at=9.5)
    fired = replay(BargeIn(0.01, played=played), played, music, mic)
    assert fired and 9.5 <= fired[0] < 10.3 and all(f >= 9.5 for f in fired)


# ---------------------------------------------------------------- the words decide
SAYING = "Got it. I'll leave that lofi playing for you, just say the word if you want a different song."


def test_his_own_words_are_not_someone_else():
    for own in ("I'll leave that lofi playing", "Got it.", "a different song", "Thank you.", ""):
        assert not interrupt.someone_else(own, SAYING), own
    for user in ("Wait, play something else.", "Owen", "stop", "No, open Spotify", "hold on"):
        assert interrupt.someone_else(user, SAYING), user


class Barge:
    maybe = False

    def heard(self, s):
        return np.ones(RATE, dtype=np.float32) * 0.05


class Reader:
    def __init__(self, *texts: str, ready: bool = True) -> None:
        self.texts, self.ready = list(texts), ready

    def quick(self, audio):
        return self.texts.pop(0) if self.texts else ""


def loud_for(li: interrupt.Listener, seconds: float = 0.5) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end and not li.done:
        li.loud()
        time.sleep(0.005)
    time.sleep(0.05)


def test_loud_echo_of_his_own_words_does_not_cut():
    cut = []
    li = interrupt.Listener(Barge(), Reader("I'll leave that lofi", "playing for you"), SAYING, cut.append)
    li.EVERY = 0.0
    loud_for(li)
    assert cut == [] and not li.done


def test_loud_words_of_the_user_cut():
    cut = []
    li = interrupt.Listener(Barge(), Reader("I'll leave that", "Wait, wait, play jazz"), SAYING, cut.append)
    li.EVERY = 0.0
    loud_for(li)
    assert cut == ["Wait, wait, play jazz"] and li.done


def test_before_whisper_is_loaded_loudness_is_enough():
    cut = []
    li = interrupt.Listener(Barge(), Reader(ready=False), SAYING, cut.append)
    li.loud()
    li.loud()
    assert cut == [""]
