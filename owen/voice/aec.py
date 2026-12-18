"""Hearing the user while Owen is talking.

Owen knows exactly what he is playing, so his own voice can be subtracted from the microphone:
- EchoCanceller: a frequency-domain adaptive filter (NLMS) learns speakers -> room -> microphone. It keeps
  what it learned between sentences. With a headset there is no echo, it learns "nothing" and stays out of the way.
- BargeIn: watches what is left after the subtraction and fires when a person is really talking.
"""
from __future__ import annotations

import threading
import time

import numpy as np

RATE = 16000
BLOCK = 320                 # 20 ms
PARTS = 20                  # filter length: 20 x 20 ms = 400 ms of room echo
GUARD = int(0.03 * RATE)    # the reference runs this much early, so a small timing error stays learnable


class EchoCanceller:
    def __init__(self, parts: int = PARTS, mu: float = 0.5) -> None:
        self.parts, self.mu = parts, mu
        bins = BLOCK + 1
        self.w = np.zeros((parts, bins), dtype=np.complex64)
        self.x = np.zeros((parts, bins), dtype=np.complex64)
        self.power = np.full(bins, 1e-3, dtype=np.float32)
        self.prev = np.zeros(BLOCK, dtype=np.float32)
        self.learn = True

    def block(self, mic: np.ndarray, ref: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """One 20 ms block (float, 16 kHz). Returns (mic without echo, estimated echo)."""
        spec = np.fft.rfft(np.concatenate([self.prev, ref]))
        self.prev = ref
        self.x = np.roll(self.x, 1, axis=0)
        self.x[0] = spec
        echo = np.fft.irfft((self.w * self.x).sum(axis=0))[BLOCK:].astype(np.float32)
        err = mic - echo
        self.power = 0.8 * self.power + 0.2 * (np.abs(self.x) ** 2).sum(axis=0)
        if self.learn and float(np.dot(ref, ref)) > 1e-4:
            e = np.fft.rfft(np.concatenate([np.zeros(BLOCK, dtype=np.float32), err]))
            grad = np.fft.irfft(np.conj(self.x) * (e / (self.power + 1e-2)), axis=1)
            grad[:, BLOCK:] = 0.0                              # keep the filter causal
            self.w += self.mu * np.fft.rfft(grad, axis=1).astype(np.complex64)
        return err, echo


def resample(x: np.ndarray, rate: int, to: int = RATE) -> np.ndarray:
    """Another sample rate, by cutting the spectrum. (scipy can do this too, but importing it took up to 26 s at the start.)"""
    if rate == to or not len(x):
        return np.asarray(x, dtype=np.float32)
    n = round(len(x) * to / rate)
    return (np.fft.irfft(np.fft.rfft(x)[:n // 2 + 1], n) * (n / len(x))).astype(np.float32)


class Reference:
    """What is being played, on the clock, so it can be lined up with microphone frames."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.samples = np.zeros(0, dtype=np.float32)
        self.start = 0.0                                       # when sample 0 leaves the speaker
        self.active = False

    def begin(self, samples: np.ndarray, rate: int, start: float) -> None:
        s = resample(samples, rate)
        with self._lock:
            self.samples, self.start, self.active = s, start, True

    def end(self) -> None:
        self.active = False

    def cut(self) -> None:
        """Playback stops now: there is no echo of what would have come next."""
        with self._lock:
            self.samples = self.samples[:max(0, int((time.perf_counter() - self.start) * RATE))]

    def at(self, t: float, n: int, lag: int = 0) -> np.ndarray:
        """n samples as played at time t, moved by lag samples. Silence outside the clip."""
        with self._lock:
            s, i = self.samples, int(round((t - self.start) * RATE)) - lag
        out = np.zeros(n, dtype=np.float32)
        a, b = max(0, i), min(len(s), i + n)
        if b > a:
            out[a - i:b - i] = s[a:b]
        return out


def find_lag(mic: np.ndarray, ref: np.ndarray, max_lag: int) -> int | None:
    """How many samples mic runs behind ref (may be negative), or None when there is no clear echo."""
    n = int(2 ** np.ceil(np.log2(len(mic) + len(ref))))
    cross = np.fft.rfft(mic, n) * np.conj(np.fft.rfft(ref, n))
    corr = np.fft.irfft(cross / (np.abs(cross) + 1e-9), n)     # phase only: sharp peak in any room
    both = np.abs(np.concatenate([corr[-max_lag:], corr[:max_lag]]))
    k = int(np.argmax(both))
    return k - max_lag if both[k] > 8 * float(np.median(both)) + 1e-6 and both[k] > 0.03 else None


class BargeIn:
    """Feed every mic frame while Owen speaks; `feed` returns True once the user is talking over him."""

    WARMUP = 1.0             # seconds used to line up the first time (afterwards the lag is known)

    def __init__(self, min_rms: float = 0.01, played=None) -> None:  # noqa: ANN001 - loopback.Played
        self.min_rms = min_rms
        self.played = played                                   # what the speakers really play: Owen + music + videos
        self.aec = EchoCanceller()
        self.ref = Reference()
        self._lags: dict[str, int | None] = {"played": None, "tts": None}
        self.lag: int | None = None
        self.leak = 0.5                                        # share of the echo that survives, learned
        self.reset()

    def _source(self) -> str:
        """The speakers' own sound when Windows hands it over; otherwise only Owen's voice is known."""
        return "played" if self.played is not None and getattr(self.played, "device", "") else "tts"

    def _at(self, t: float, n: int, lag: int = 0) -> np.ndarray:
        return self.played.at(t, n, lag) if self.src == "played" else self.ref.at(t, n, lag)

    def reset(self) -> None:
        src = self._source()
        if getattr(self, "src", src) != src:                   # the other reference has its own timing and room
            self.aec = EchoCanceller()
        self.src = src
        self.lag = self._lags[src]
        self._mic: list[tuple[float, np.ndarray]] = []
        self.clean: list[np.ndarray] = []
        self._hot = 0
        self._soft = 0
        self._maybe_until = 0.0
        self._seen = 0.0

    @property
    def maybe(self) -> bool:
        """Something soft is left after removing Owen's voice: worth reading with Whisper. Stays true for a moment
        after it, so that a short "okay stop" is read once it is complete."""
        return self._seen < self._maybe_until

    def feed(self, frame: np.ndarray, t: float) -> bool:
        """frame: int16 or float mono 16 kHz whose first sample was heard at time t."""
        f = frame.astype(np.float32) / (32768.0 if frame.dtype == np.int16 else 1.0)
        self._seen += len(f) / RATE
        if self.lag is None:
            self._mic.append((t, f))
            if self._seen < self.WARMUP:
                return False
            mic = np.concatenate([m for _, m in self._mic])
            ref = self._at(self._mic[0][0], len(mic))
            lag = find_lag(mic, ref, RATE // 2)
            self.lag = 0 if lag is None else lag - GUARD
            if lag is not None:
                self._lags[self.src] = self.lag
            pending, self._mic = self._mic, []
            fired = False
            for _ in range(2 if lag is not None else 1):       # a second pass over the first second to learn faster
                self.clean, self._hot = [], 0
                for tt, m in pending:
                    fired = self._step(m, tt)
            self._hot = 0
            return fired and lag is None
        return self._step(f, t)

    def _step(self, f: np.ndarray, t: float) -> bool:
        ref = self._at(t, len(f), self.lag or 0)
        errs, echoes = [], []
        for i in range(0, len(f) - BLOCK + 1, BLOCK):
            e, y = self.aec.block(f[i:i + BLOCK], ref[i:i + BLOCK])
            errs.append(e)
            echoes.append(y)
        e, y = np.concatenate(errs), np.concatenate(echoes)
        self.clean.append(e)
        le, ly = float(np.sqrt(np.mean(e * e))), float(np.sqrt(np.mean(y * y)))
        loud = le > max(self.min_rms, 2.5 * self.leak * ly)
        self._hot = self._hot + 1 if loud else max(0, self._hot - 1)
        soft = le > max(0.7 * self.min_rms, 1.3 * self.leak * ly)
        self._soft = min(8, self._soft + 1) if soft else max(0, self._soft - 1)
        if soft and self._soft >= 2:
            self._maybe_until = self._seen + 0.8
        self.aec.learn = not loud or self._hot > 12            # don't learn the user's voice as echo
        if not loud and ly > 1e-3:
            self.leak = min(1.0, max(0.05, 0.95 * self.leak + 0.05 * le / ly))
        return self._hot >= 3                                  # about a quarter of a second of speech

    def heard(self, seconds: float = 1.2) -> np.ndarray:
        """The user's first words (without Owen's voice), to put in front of the recording."""
        if not self.clean:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(self.clean)[-int(seconds * RATE):]

