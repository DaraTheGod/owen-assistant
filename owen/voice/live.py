"""Live hearing: the voice goes to a speech service while the user talks, and the words come back as they are said.

Before, the words were only worked out after a pause or after the user stopped, and Owen waited 1-3.5 s for the
cloud ears (once 6.5 s for nothing). A test on the user's own voice (docs/reports/2026-12-18-live-hearing.md):
the live service had the text ready the moment the user stopped and got 4 of 5 sentences fully right, against 0 for
Whisper and 1 for the cloud ears. So it is the main listener now; Whisper stays for the wake word, fixed commands
("stop", "volume up") and the spoken "yes", and the cloud ears hear the recording only when the live service fails.

Service: AssemblyAI streaming v3 (a websocket; billed by the time the connection is open, so one connection per
request, closed as soon as the request has been heard). Key: ASSEMBLYAI_API_KEY in .env."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import urllib.parse
from types import SimpleNamespace
from typing import Any, Awaitable, Callable

import numpy as np

log = logging.getLogger("owen.live")

URL = "wss://streaming.assemblyai.com/v3/ws"
MODEL = "assemblyai-stt-3-7-realtime-agent"     # the service's most accurate model for talking to an assistant
RATE = 16000
KEY = "ASSEMBLYAI_API_KEY"
# Words the service should hear right. Only app names and the user's own list: nothing private.
APP_NAMES = ["Owen", "YouTube", "Chrome", "Google Chrome", "VS Code", "Visual Studio Code", "Photopea", "Telegram",
             "Messenger", "Gmail", "Outlook", "Spotify", "Canva", "Figma", "Notepad", "File Explorer", "PowerShell"]
MOST_TERMS = 100

Connect = Callable[[str, dict], Awaitable[Any]]   # (url, headers) -> websocket with send_bytes/send_str/receive/close


def keyterms(extra: Any = None, name: str = "Owen") -> list[str]:
    words = [name, *APP_NAMES]
    if isinstance(extra, str):
        extra = [w.strip() for w in extra.split(",")]
    words += [str(w).strip() for w in (extra or [])]
    seen: set[str] = set()
    out = []
    for w in words:
        if w and len(w) <= 50 and w.lower() not in seen:
            seen.add(w.lower())
            out.append(w)
    return out[:MOST_TERMS]


def available() -> bool:
    return bool(os.environ.get(KEY, "").strip())


async def _aiohttp_connect(url: str, headers: dict) -> Any:
    import aiohttp
    session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=4))
    try:
        ws = await session.ws_connect(url, headers=headers, heartbeat=None, autoping=True)
    except BaseException:
        await session.close()
        raise
    close = ws.close

    async def close_both() -> None:
        try:
            await close()
        finally:
            await session.close()
    ws.close = close_both               # the session goes with the connection
    return ws


class Live:
    """One request heard live. `feed` takes mic frames from any thread; everything else runs on `loop`.

    The connection opens at once (it takes ~0.8 s); frames heard meanwhile wait and are sent when it is open."""

    def __init__(self, loop: asyncio.AbstractEventLoop, key: str, *, terms: list[str] | None = None,
                 on_text: Callable[[str], None] | None = None, connect: Connect | None = None,
                 model: str = MODEL, on_billed: Callable[[float], None] | None = None,
                 on_problem: Callable[[str], None] | None = None) -> None:
        self.loop, self._key, self._on_text = loop, key, on_text
        self._on_billed, self._on_problem = on_billed, on_problem      # seconds billed; what is wrong with the key
        self._billed = False
        self._t_open = 0.0
        self._connect = connect or _aiohttp_connect
        self._params = {"sample_rate": RATE, "encoding": "pcm_s16le", "speech_model": model,
                        "keyterms_prompt": json.dumps(terms or keyterms())}
        self.turns: dict[int, str] = {}          # turn number -> its latest text
        self.final: set[int] = set()             # turns the service has finished (formatted)
        self.failed = False
        self.opened_s: float | None = None       # how long the connection took
        self._ws: Any = None
        self._queue: asyncio.Queue[bytes | None] | None = None
        self._open = asyncio.Event()
        self._closed = asyncio.Event()
        self._changed = asyncio.Event()
        self._job: Any = None
        self._ending = False

    # ---------- any thread ----------
    def start(self) -> None:
        self._job = asyncio.run_coroutine_threadsafe(self._run(), self.loop)

    def feed(self, frame: np.ndarray) -> None:
        if self.failed or self._ending:
            return
        data = np.asarray(frame).astype(np.int16).tobytes()
        try:
            self.loop.call_soon_threadsafe(self._put, data)
        except RuntimeError:                       # the loop is gone: Owen is closing
            self.failed = True

    def stop(self) -> None:
        """End it from any thread (never waits)."""
        try:
            asyncio.run_coroutine_threadsafe(self.close(), self.loop)
        except RuntimeError:
            pass

    def text(self) -> str:
        return " ".join(t for _, t in sorted(self.turns.items()) if t).strip()

    # ---------- on the loop ----------
    def _put(self, data: bytes | None) -> None:
        if self._queue is None:
            self._queue = asyncio.Queue()
        self._queue.put_nowait(data)

    async def _run(self) -> None:
        if self._queue is None:
            self._queue = asyncio.Queue()
        t0 = time.monotonic()
        try:
            self._ws = await asyncio.wait_for(
                self._connect(f"{URL}?{urllib.parse.urlencode(self._params)}", {"Authorization": self._key}), 5)
        except Exception as e:  # noqa: BLE001 - hearing must never break: the cloud ears take over
            log.info("live hearing unavailable (%s)", type(e).__name__)
            from owen.voice.live_usage import classify
            self._tell_problem(classify(getattr(e, "status", None), str(e)))
            self._fail()
            return
        self._t_open = time.monotonic()
        self.opened_s = self._t_open - t0
        self._open.set()
        sender = asyncio.ensure_future(self._send())
        try:
            await self._receive()
        except Exception as e:  # noqa: BLE001
            if not self._ending:
                log.info("live hearing stopped (%s)", type(e).__name__)
                self.failed = True
        finally:
            sender.cancel()
            if not self._billed:                 # no word from the service on its bill: count the time it was open
                self._bill(time.monotonic() - self._t_open)
            self._closed.set()
            self._changed.set()
            try:
                await self._ws.close()
            except Exception:  # noqa: BLE001
                pass

    def _bill(self, seconds: float) -> None:
        self._billed = True
        if self._on_billed:
            try:
                self._on_billed(float(seconds))
            except Exception:  # noqa: BLE001 - counting must never break hearing
                log.exception("live usage")

    def _tell_problem(self, text: str) -> None:
        if self._on_problem:
            try:
                self._on_problem(text)
            except Exception:  # noqa: BLE001
                log.exception("live problem")

    def _fail(self) -> None:
        self.failed = True
        self._open.set()
        self._closed.set()
        self._changed.set()

    async def _send(self) -> None:
        assert self._queue is not None
        while True:
            data = await self._queue.get()
            if data is None:
                return
            await self._ws.send_bytes(data)

    async def _receive(self) -> None:
        import aiohttp
        while True:
            msg = await self._ws.receive()
            if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING,
                            aiohttp.WSMsgType.ERROR):
                if not self._ending:
                    reason = str(getattr(msg, "extra", "") or "")
                    log.info("live hearing closed early (%s %s)", msg.data if msg.type == aiohttp.WSMsgType.CLOSE
                             else msg.type, reason)
                    self.failed = True
                    if "concurrent" not in reason.lower():
                        from owen.voice.live_usage import classify
                        self._tell_problem(classify(None, reason))
                return
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            m = json.loads(msg.data)
            kind = m.get("type")
            if kind == "Begin":
                self._tell_problem("")                # the key works
            elif kind == "Turn":
                n = int(m.get("turn_order", 0))
                self.turns[n] = (m.get("transcript") or "").strip()
                if m.get("end_of_turn") and m.get("turn_is_formatted"):
                    self.final.add(n)
                self._changed.set()
                if self._on_text and (now := self.text()):
                    try:
                        self._on_text(now)
                    except Exception:  # noqa: BLE001 - the caption is a nicety
                        log.exception("live caption")
            elif kind == "Error":
                log.info("live hearing error %s: %s", m.get("error_code"), m.get("error"))
                self.failed = True
                from owen.voice.live_usage import classify
                if problem := classify(None, str(m.get("error", ""))):
                    self._tell_problem(problem)
            elif kind == "Termination":
                if (billed := m.get("session_duration_seconds")) is not None:
                    self._bill(float(billed))
                return

    def _settled(self) -> bool:
        return all(n in self.final for n, t in self.turns.items() if t)

    async def settle(self, timeout: float = 2.5) -> str | None:
        """Everything said so far, finished and punctuated. The session stays open (the user may go on).
        None when the service can't help (then the cloud ears hear the recording)."""
        deadline = time.monotonic() + timeout
        try:
            await asyncio.wait_for(self._open.wait(), max(0.05, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            log.info("live hearing: no connection in time")
            return None
        if self.failed and not self.turns:
            return None
        if self._ws is not None and not self._closed.is_set():
            try:
                await self._ws.send_str(json.dumps({"type": "ForceEndpoint"}))   # "the user has stopped"
            except Exception:  # noqa: BLE001
                pass
        while not self._settled() and not self._closed.is_set():
            left = deadline - time.monotonic()
            if left <= 0:
                log.info("live hearing: last words not finished in time")
                break
            self._changed.clear()
            try:
                await asyncio.wait_for(self._changed.wait(), left)
            except asyncio.TimeoutError:
                pass
        text = self.text()
        return text or (None if self.failed or not self._settled() else "")

    async def close(self) -> None:
        """Stop sending, end the session (billing stops), never raises."""
        if self._ending:
            return
        self._ending = True
        self._put(None)
        if self._ws is not None and not self._closed.is_set():
            try:
                await self._ws.send_str(json.dumps({"type": "Terminate"}))
                await asyncio.wait_for(self._closed.wait(), 3)
            except Exception:  # noqa: BLE001
                pass
        if self._ws is not None and not self._closed.is_set():
            try:
                await self._ws.close()
            except Exception:  # noqa: BLE001
                pass


class Tap:
    """A mic whose frames also go to `send` (the recorder reads it like the mic itself)."""

    def __init__(self, mic: Any, send: Callable[[np.ndarray], None]) -> None:
        self._mic, self._send = mic, send

    def read(self, timeout: float = 0.5) -> np.ndarray | None:
        f = self._mic.read(timeout=timeout)
        if f is not None:
            try:
                self._send(f)
            except Exception:  # noqa: BLE001 - never break the microphone
                log.exception("live tap")
        return f

    def __getattr__(self, name: str) -> Any:
        return getattr(self._mic, name)


def message(kind: str, **fields: Any) -> SimpleNamespace:
    """A websocket text message (for fakes in tests)."""
    import aiohttp
    return SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data=json.dumps({"type": kind, **fields}))
