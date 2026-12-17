"""What the laptop itself is playing (music, a video, a call), so it can be taken out of the microphone.

Windows can hand over the sound it sends to the speakers ("loopback"). The echo canceller (aec.py) learns how that sound
comes back into the microphone and subtracts it: what is left is the room and the user. Nothing is stored or sent."""
from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import HRESULT, POINTER, c_uint32, c_uint64, c_void_p, cast

import numpy as np

from owen.voice.aec import BLOCK, GUARD, RATE, EchoCanceller, find_lag

log = logging.getLogger(__name__)
KEEP_S = 12
LOOPBACK, SILENT = 0x00020000, 0x2


class Played:
    """The last seconds of played sound on the clock (16 kHz mono). Nothing arrives while nothing plays: that is silence."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buf = np.zeros(KEEP_S * RATE, dtype=np.float32)
        self._end = 0                             # clock position (in samples) just after the newest sample
        self._loud_at = float("-inf")
        self.device = ""

    def put(self, t: float, x: np.ndarray) -> None:
        if not len(x):
            return
        new = len(x)
        with self._lock:
            at = round(t * RATE)
            if abs(at - self._end) < RATE // 25:  # the next packet: its time stamp may be off by a few milliseconds
                at = self._end
            size = len(self._buf)
            if at < self._end:                    # the clock jumped back: start again
                self._buf[:] = 0
                self._end = at
            x = np.concatenate([np.zeros(min(at - self._end, size), dtype=np.float32), x])[-size:]
            self._buf = np.concatenate([self._buf[len(x):], x])
            self._end = at + new
            if float(np.abs(x).max()) > 1e-3:
                self._loud_at = self._end / RATE

    def at(self, t: float, n: int, lag: int = 0) -> np.ndarray:
        """n samples as played from time t on, moved by lag."""
        out = np.zeros(n, dtype=np.float32)
        with self._lock:
            i = round(t * RATE) - lag - (self._end - len(self._buf))
            a, b = max(0, i), min(len(self._buf), i + n)
            if b > a:
                out[a - i:b - i] = self._buf[a:b]
        return out

    def active(self, t: float) -> bool:
        return t - self._loud_at < 1.0


class To16k:
    """Any rate, in pieces, without clicks at the seams."""

    def __init__(self, rate: int) -> None:
        self.step = rate / RATE
        taps = 2 * int(8 * self.step) + 1
        k = np.arange(taps) - taps // 2
        fir = np.sinc(k / self.step * 0.95) * np.hamming(taps)
        self.fir = (fir / fir.sum()).astype(np.float32)
        self.tail = np.zeros(taps - 1, dtype=np.float32)
        self.pos = 0.0

    def __call__(self, x: np.ndarray) -> np.ndarray:
        y = np.concatenate([self.tail, x])
        self.tail = y[-(len(self.fir) - 1):]
        low = np.convolve(y, self.fir, "valid")
        at = np.arange(self.pos, len(low), self.step)
        self.pos = (at[-1] + self.step if len(at) else self.pos) - len(low)
        return np.interp(at, np.arange(len(low)), low).astype(np.float32)


class Loopback:
    """Records what goes to the Windows default speakers, on its own thread; follows when another device is chosen."""

    def __init__(self) -> None:
        self.played = Played()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="owen-loopback", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        import comtypes
        comtypes.CoInitialize()
        wait, told = 1.0, False
        while not self._stop.is_set():
            try:
                self._record()
                wait = 1.0
            except Exception as e:  # noqa: BLE001 - no speakers, device unplugged: try again, hearing goes on without it
                if not told:
                    log.info("can't listen to the laptop's own sound now: %s", type(e).__name__)
                    told = True
                self._stop.wait(wait)
                wait = min(60.0, 2 * wait)

    def _record(self) -> None:
        from comtypes import CLSCTX_ALL, COMMETHOD, GUID, IUnknown
        from pycaw.pycaw import AudioUtilities, IAudioClient

        class Capture(IUnknown):
            _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
            _methods_ = (
                COMMETHOD([], HRESULT, "GetBuffer", (["out"], POINTER(c_void_p), "data"), (["out"], POINTER(c_uint32), "n"),
                          (["out"], POINTER(c_uint32), "flags"), (["out"], POINTER(c_uint64), "pos"),
                          (["out"], POINTER(c_uint64), "qpc")),
                COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "n")),
                COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(c_uint32), "n")))
        dev = AudioUtilities.GetSpeakers()
        client = dev._dev.Activate(IAudioClient._iid_, CLSCTX_ALL, None).QueryInterface(IAudioClient)
        fmt = client.GetMixFormat()
        rate, channels = fmt.contents.nSamplesPerSec, fmt.contents.nChannels
        if fmt.contents.wBitsPerSample != 32:
            raise RuntimeError("unusual sound format")
        client.Initialize(0, LOOPBACK, 2_000_000, 0, fmt, None)
        cap = client.GetService(Capture._iid_).QueryInterface(Capture)
        down, mine, check = To16k(rate), dev.id, time.monotonic() + 3
        client.Start()
        self.played.device = mine
        log.info("listening to what %s plays, to take it out of the microphone", dev.FriendlyName)
        try:
            while not self._stop.is_set():
                while cap.GetNextPacketSize():
                    data, n, flags, _, qpc = cap.GetBuffer()
                    if flags & SILENT or not data:
                        x = np.zeros(n, dtype=np.float32)
                    else:
                        x = np.ctypeslib.as_array(cast(data, POINTER(ctypes.c_float)), (n * channels,)).reshape(n, channels).mean(axis=1)
                    cap.ReleaseBuffer(n)
                    self.played.put(qpc / 1e7, down(x))
                if time.monotonic() > check:
                    check = time.monotonic() + 3
                    if AudioUtilities.GetSpeakers().id != mine:
                        return                     # headphones went in or out: start again on the new one
                self._stop.wait(0.02)
        finally:
            client.Stop()


class Cleaner:
    """Microphone frame in, the same frame without the laptop's own sound out (20 ms later).

    Subtracting alone leaves half of it (the microphone has its own noise filter), so what is left of the played sound
    is also turned down where it is louder than the rest. Measured with a real recording, a video as loud as the user:
    whole commands understood 13 of 18 before, 17 of 18 after."""

    LINE_UP = 1.5                                 # seconds needed to find how far the microphone runs behind

    def __init__(self, played: Played) -> None:
        self.played = played
        self.window = np.sqrt(np.hanning(2 * BLOCK + 1)[:-1]).astype(np.float32)
        self.again()

    def again(self) -> None:
        """Forget the room: other speakers, or the first time."""
        self.device = self.played.device
        self.aec = EchoCanceller(parts=10, mu=0.2)
        self.lag: int | None = None
        self._wait: list[tuple[float, np.ndarray]] = []
        self._try_at = float("-inf")
        self._on = False
        self._rest()

    def _rest(self) -> None:
        z = np.zeros(BLOCK, dtype=np.float32)
        self._err, self._echo, self._out = z, z, z
        self._pe = self._py = None

    def clean(self, frame: np.ndarray, t: float) -> np.ndarray:
        if self.device != self.played.device:
            self.again()
        if not self.played.active(t):
            self._on, self._wait = False, []
            return frame
        x = frame.astype(np.float32) / 32768.0
        if self.lag is None:
            self._line_up(x, t)
            return frame
        if not self._on:
            self._on = True
            self._rest()
        ref = self.played.at(t, len(x), self.lag)
        out = np.concatenate([self._block(x[i:i + BLOCK], ref[i:i + BLOCK]) for i in range(0, len(x) - BLOCK + 1, BLOCK)])
        if len(out) != len(x) or not np.isfinite(out).all():
            self.again()
            return frame
        return (np.clip(out, -1, 1) * 32767).astype(np.int16)

    def _line_up(self, x: np.ndarray, t: float) -> None:
        self._wait.append((t, x))
        n = int(self.LINE_UP * RATE / len(x))
        if len(self._wait) < n or t < self._try_at:
            del self._wait[:-n]
            return
        mic, start = np.concatenate([w for _, w in self._wait]), self._wait[0][0]
        lag = find_lag(mic, self.played.at(start, len(mic)), RATE // 2)
        self._try_at = t + 2.0                    # a headset: there is nothing to find, look again now and then
        if lag is None:
            return
        self.lag = lag - GUARD
        log.info("the laptop's own sound is taken out of the microphone (%d ms behind)", 1000 * lag // RATE)
        for _ in range(2):                        # learn the room from what was just heard
            for tt, w in self._wait:
                ref = self.played.at(tt, len(w), self.lag)
                for i in range(0, len(w) - BLOCK + 1, BLOCK):
                    self.aec.block(w[i:i + BLOCK], ref[i:i + BLOCK])
        self._wait = []

    def _block(self, mic: np.ndarray, ref: np.ndarray) -> np.ndarray:
        err, echo = self.aec.block(mic, ref)
        a = np.fft.rfft(np.concatenate([self._err, err]) * self.window)
        b = np.fft.rfft(np.concatenate([self._echo, echo]) * self.window)
        self._err, self._echo = err, echo
        pa, pb = np.abs(a) ** 2, np.abs(b) ** 2
        self._pe = pa if self._pe is None else 0.5 * self._pe + 0.5 * pa
        self._py = pb if self._py is None else 0.5 * self._py + 0.5 * pb
        y = np.fft.irfft(a * np.maximum(0.15, 1 - self._py / (self._pe + 1e-12))) * self.window
        out = self._out + y[:BLOCK]
        self._out = y[BLOCK:]
        return out.astype(np.float32)
