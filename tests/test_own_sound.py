"""Taking what the laptop plays out of the microphone - with made-up sound, no devices."""
from __future__ import annotations

import queue
from collections import deque

import numpy as np

from owen.voice.audio import FRAME, RATE, Mic
from owen.voice.loopback import KEEP_S, Cleaner, Played, To16k
from tests.test_voice_turns import talk


def level(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x.astype(np.float32) ** 2)))


def room(video: np.ndarray, delay_s: float = 0.15) -> np.ndarray:
    path = np.zeros(1600, dtype=np.float32)
    path[[0, 180, 700]] = [0.6, 0.25, 0.1]
    return np.concatenate([np.zeros(int(delay_s * RATE), dtype=np.float32), np.convolve(video, path)])[:len(video)].astype(np.float32)


def run(mic: np.ndarray, played: Played, cleaner: Cleaner, t0: float = 100.0) -> np.ndarray:
    pcm = (np.clip(mic, -1, 1) * 32767).astype(np.int16)
    return np.concatenate([cleaner.clean(pcm[i:i + FRAME], t0 + i / RATE) for i in range(0, len(pcm) - FRAME + 1, FRAME)]) / 32768


def test_a_video_is_taken_out_and_the_user_stays():
    video, user = talk(10, 0.05, 1), talk(2, 0.03, 2)
    played = Played()
    played.put(100.0, video)
    heard = room(video)
    alone = run(heard, played, Cleaner(played))
    assert level(alone[6 * RATE:]) < 0.3 * level(heard[6 * RATE:len(alone)])
    heard[7 * RATE:9 * RATE] += user
    both = run(heard, played, Cleaner(played))
    late = both[7 * RATE + 320:9 * RATE + 320]                      # 20 ms later
    n = min(len(late), len(user))
    assert np.corrcoef(late[:n], user[:n])[0, 1] > 0.7


def test_nothing_playing_or_a_headset_changes_nothing():
    user = talk(4, 0.03, 2)
    played = Played()
    pcm = (user * 32767).astype(np.int16)[:len(user) // FRAME * FRAME] / 32768
    assert np.array_equal(run(user, played, Cleaner(played)), pcm)
    played.put(100.0, talk(4, 0.05, 1))                             # plays, but the microphone doesn't hear it
    c = Cleaner(played)
    assert np.array_equal(run(user, played, c), pcm) and c.lag is None


def test_other_speakers_are_learned_anew():
    video, played = talk(10, 0.05, 1), Played()
    played.put(100.0, video)
    c = Cleaner(played)
    run(room(video)[:4 * RATE], played, c)
    assert c.lag is not None
    played.device = "headset"
    c.clean(np.zeros(FRAME, dtype=np.int16), 104.0)
    assert c.lag is None


def test_played_sound_stays_on_the_clock():
    p = Played()
    a, b = np.full(1600, 0.1, dtype=np.float32), np.full(1600, 0.2, dtype=np.float32)
    p.put(50.0, a)
    p.put(50.103, b)                                                # 3 ms late: still the next packet
    assert np.allclose(p.at(50.0, 3200), np.concatenate([a, b]))
    p.put(51.0, a)                                                  # a pause is silence
    assert level(p.at(50.3, 1600)) == 0 and np.allclose(p.at(51.0, 1600), 0.1)
    assert p.active(51.9) and not p.active(53.0)
    p.put(200.0, b)                                                 # a long pause
    assert np.allclose(p.at(200.0, 1600), 0.2) and level(p.at(198.0, 1600)) == 0 and len(p._buf) == KEEP_S * RATE


def test_any_rate_in_pieces():
    for rate in (48000, 44100):
        x = np.sin(2 * np.pi * 440 * np.arange(rate) / rate).astype(np.float32)
        to = To16k(rate)
        y = np.concatenate([to(x[i:i + 480]) for i in range(0, rate, 480)])
        spec = np.abs(np.fft.rfft(y[1000:15000]))
        assert abs(len(y) - RATE) < 60 and abs(spec.argmax() * RATE / 14000 - 440) < 3 and 0.9 < np.abs(y[1000:15000]).max() < 1.1


def test_the_microphone_goes_on_when_cleaning_breaks():
    m = Mic.__new__(Mic)
    m.q, m._room = queue.Queue(), deque(maxlen=50)
    f = np.ones(FRAME, dtype=np.int16)
    for t in (1.0, 2.0, 0.0):
        m.q.put((t, f))
    m.cleaner = lambda x, t: x * 2
    assert m.read()[0] == 2

    def broken(x, t):
        raise ValueError
    m.cleaner = broken
    assert m.read()[0] == 1 and m.cleaner is None and m.read()[0] == 1