"""Low-level audio: mic frames, playback with level metering, beeps."""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from typing import Callable

import numpy as np
import sounddevice as sd

log = logging.getLogger(__name__)

RATE = 16000
FRAME = 1280  # 80 ms at 16 kHz (what openwakeword expects)


def rms(x: np.ndarray) -> float:
    if x.size == 0:
        return 0.0
    f = x.astype(np.float32)
    if x.dtype == np.int16:
        f /= 32768.0
    return float(np.sqrt(np.mean(f * f)))


# Inputs that are not a real microphone (ASUS "System Virtual Line" carries system audio, not your voice).
_NOT_MIC = ("virtual line", "stereo mix", "sound mapper", "primary sound capture", "what u hear", "loopback")
_MIC_WORDS = ("microphone", "mic", "headset", "array")


def pick_input(devices: list[dict], default_index: int | None, wanted: int | str | None = None) -> int | None:
    """Choose the input device index. `wanted` may be an index or part of a device name.
    With nothing wanted: keep the Windows default unless it is a virtual/loopback line,
    otherwise take the first device whose name looks like a real microphone."""
    inputs = [(i, d) for i, d in enumerate(devices) if d.get("max_input_channels", 0) > 0]
    if isinstance(wanted, int):
        return wanted
    if isinstance(wanted, str) and wanted.strip():
        w = wanted.strip().lower()
        for i, d in inputs:
            if w in d["name"].lower():
                return i
        log.warning("no input device matching %r - choosing automatically", wanted)

    def ok(name: str) -> bool:
        n = name.lower()
        return not any(b in n for b in _NOT_MIC)

    if default_index is not None and 0 <= default_index < len(devices):
        d = devices[default_index]
        if d.get("max_input_channels", 0) > 0 and ok(d["name"]):
            return default_index
    for i, d in inputs:  # devices are listed MME first, which opens most reliably at 16 kHz
        n = d["name"].lower()
        if ok(n) and any(m in n for m in _MIC_WORDS) and "noise-cancelling" not in n:
            return i
    for i, d in inputs:
        if ok(d["name"]):
            return i
    return default_index


def choose_input(wanted: int | str | None = None) -> int | None:
    try:
        default = sd.default.device[0]
        idx = pick_input(list(sd.query_devices()), default if default is not None and default >= 0 else None, wanted)
    except Exception:  # noqa: BLE001 - fall back to PortAudio's default
        log.exception("could not list audio devices")
        return None if wanted is None else wanted  # type: ignore[return-value]
    if idx is not None:
        log.info("microphone: [%d] %s", idx, sd.query_devices(idx)["name"])
    return idx


class Mic:
    """Always-open 16 kHz mono int16 input stream; frames go into a queue. Can be muted."""

    def __init__(self, device: int | str | None = None) -> None:
        self.q: queue.Queue[tuple[float, np.ndarray]] = queue.Queue(maxsize=200)      # (when it was heard, frame)
        self.cleaner: Callable[[np.ndarray, float], np.ndarray] | None = None         # takes out what the laptop plays
        self._clock = 0.0
        self.on_frame: Callable[[np.ndarray, float], None] | None = None   # (frame, time heard) while muted
        self.muted = threading.Event()
        self._room: deque[float] = deque(maxlen=50)     # how loud the last 4 seconds were
        device = choose_input(device)
        self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16",
                                      blocksize=FRAME, device=device, callback=self._cb)

    def _cb(self, indata, frames, time_info, status) -> None:  # noqa: ANN001 - sounddevice signature
        heard = time.perf_counter() - frames / RATE
        self._clock += frames / RATE              # sound cards count more evenly than Windows calls back
        self._clock = heard if abs(heard - self._clock) > 0.05 else self._clock + 0.01 * (heard - self._clock)
        if self.muted.is_set():
            if self.on_frame is not None:         # Owen is talking: someone may be talking over him
                self.on_frame(indata[:, 0].copy(), heard)
            return
        try:
            self.q.put_nowait((self._clock, indata[:, 0].copy()))
        except queue.Full:
            pass

    def start(self) -> None:
        self._stream.start()

    def stop(self) -> None:
        self._stream.stop()
        self._stream.close()

    def clear(self) -> None:
        while not self.q.empty():
            try:
                self.q.get_nowait()
            except queue.Empty:
                break

    def push(self, audio: np.ndarray) -> None:
        """Put already-recorded speech back at the start of the line (the words that interrupted Owen)."""
        pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
        for i in range(0, len(pcm) - FRAME + 1, FRAME):
            try:
                self.q.put_nowait((0.0, pcm[i:i + FRAME]))
            except queue.Full:
                return

    def read(self, timeout: float = 0.5) -> np.ndarray | None:
        try:
            heard, f = self.q.get(timeout=timeout)
        except queue.Empty:
            return None
        if self.cleaner and heard:
            try:
                f = self.cleaner(f, heard)
            except Exception:  # noqa: BLE001 - hearing goes on without it
                log.exception("cleaning the microphone")
                self.cleaner = None
        self._room.append(rms(f))
        return f

    def threshold(self, most: float) -> float:
        """How loud speech has to be right now: `most`, and less in a quiet room, so a soft voice is heard too."""
        return quiet_limit(list(self._room), most)


def quiet_limit(levels: list[float], most: float) -> float:
    if len(levels) < 12:
        return most
    return float(min(most, max(0.35 * most, 4 * float(np.median(levels)))))


def play(samples: np.ndarray, rate: int, device: int | str | None = None,
         on_level: Callable[[float], None] | None = None, stop: threading.Event | None = None,
         on_start: Callable[[np.ndarray, int, float], None] | None = None) -> None:
    """Blocking playback of float32 mono samples, reporting RMS level every ~30 ms."""
    samples = samples.astype(np.float32).reshape(-1)
    block = max(256, rate // 33)
    pos = 0
    with sd.OutputStream(samplerate=rate, channels=1, dtype="float32", device=device, blocksize=block) as out:
        if on_start:
            on_start(samples, rate, time.perf_counter() + float(out.latency))
        while pos < len(samples):
            if stop is not None and stop.is_set():
                out.abort()                       # silence now, not after the buffer has played out
                break
            chunk = samples[pos:pos + block]
            out.write(chunk.reshape(-1, 1))
            if on_level:
                on_level(min(1.0, rms(chunk) * 4))
            pos += block
    if on_level:
        on_level(0.0)


def tone(freqs: tuple[float, ...] = (880.0, 1320.0), dur: float = 0.09, rate: int = 24000, vol: float = 0.25) -> np.ndarray:
    parts = []
    for f in freqs:
        t = np.arange(int(rate * dur)) / rate
        env = np.minimum(1, np.minimum(t, dur - t) * 60)  # 16 ms fade in/out
        parts.append(vol * env * np.sin(2 * np.pi * f * t))
    return np.concatenate(parts).astype(np.float32)


def beep(kind: str = "wake", device: int | str | None = None) -> None:
    freqs = {"wake": (880.0, 1320.0), "done": (1320.0, 880.0), "error": (330.0, 220.0)}.get(kind, (880.0,))
    try:
        play(tone(freqs), 24000, device)
    except Exception:  # noqa: BLE001 - a beep must never crash the loop
        log.exception("beep failed")
