"""Live hearing: words while the user talks, the finished text when they stop - with a fake service, no network."""
from __future__ import annotations

import asyncio
import json
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import numpy as np

from owen.core.app import Owen
from owen.core.state import State
from owen.llm.router import Router
from owen.voice import live as livemod
from owen.voice.live import Live, Tap, keyterms, message
from tests.conftest import FakeLLM, reply

RATE = 16000


class FakeService:
    """Answers like the speech service: partial words while audio comes, the finished turn on ForceEndpoint."""

    def __init__(self, partial: list[str], final: str | None, fail: bool = False) -> None:
        self.partial, self.final, self.fail = partial, final, fail
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.audio: list[bytes] = []
        self.sent: list[str] = []
        self.url = ""
        self.headers: dict = {}
        self.closed = False

    async def connect(self, url: str, headers: dict) -> "FakeService":
        if self.fail:
            raise aiohttp.ClientConnectionError("offline")
        self.url, self.headers = url, headers
        return self

    async def send_bytes(self, data: bytes) -> None:
        self.audio.append(data)
        if len(self.audio) <= len(self.partial):
            self.inbox.put_nowait(message("Turn", turn_order=0, transcript=self.partial[len(self.audio) - 1],
                                          end_of_turn=False, turn_is_formatted=False))

    async def send_str(self, text: str) -> None:
        kind = json.loads(text)["type"]
        self.sent.append(kind)
        if kind == "ForceEndpoint" and self.final is not None:
            self.inbox.put_nowait(message("Turn", turn_order=0, transcript=self.final, end_of_turn=True,
                                          turn_is_formatted=True))
        if kind == "Terminate":
            self.inbox.put_nowait(message("Termination"))

    async def receive(self) -> SimpleNamespace:
        return await self.inbox.get()

    async def close(self) -> None:
        self.closed = True


async def fed(service: FakeService, frames: int = 3, **kw) -> tuple[Live, list[str]]:
    shown: list[str] = []
    live = Live(asyncio.get_running_loop(), "k", on_text=shown.append, connect=service.connect, **kw)
    live.start()
    for _ in range(frames):
        live.feed(np.ones(1280, dtype=np.int16))
    for _ in range(50):
        await asyncio.sleep(0.01)
        if len(service.audio) >= frames:
            break
    return live, shown


async def test_words_come_while_talking_and_the_finished_text_when_done():
    service = FakeService(["open", "open you", "open youtube"], "Open YouTube.")
    live, shown = await fed(service)
    assert shown == ["open", "open you", "open youtube"]          # the caption grows word by word
    assert await live.settle() == "Open YouTube."
    assert service.sent == ["ForceEndpoint"] and len(service.audio) == 3
    assert service.headers == {"Authorization": "k"} and "speech_model=assemblyai-stt-3-7-realtime-agent" in service.url
    await live.close()
    assert service.sent[-1] == "Terminate" and service.closed     # billing stops


async def test_offline_means_the_cloud_ears_take_over():
    live, shown = await fed(FakeService([], None, fail=True))
    assert await live.settle(timeout=0.5) is None and live.failed and shown == []
    live.feed(np.ones(1280, dtype=np.int16))                         # never raises
    await live.close()


async def test_a_slow_last_word_still_gives_what_was_heard():
    live, _ = await fed(FakeService(["search jar", "search jar of love"], None))
    assert await live.settle(timeout=0.2) == "search jar of love"
    await live.close()


async def test_silence_is_no_words_not_a_failure():
    live, _ = await fed(FakeService([], ""))
    assert await live.settle(timeout=0.5) == ""
    await live.close()


def test_keyterms_are_app_names_and_the_users_list_only():
    terms = keyterms("Dara, Canva, youtube", "Owen")
    assert terms[0] == "Owen" and "Dara" in terms and "Photopea" in terms
    assert len([t for t in terms if t.lower() == "youtube"]) == 1 and len(terms) <= 100


def test_tap_passes_every_frame_on():
    got: list = []
    mic = SimpleNamespace(read=lambda timeout=0.5: np.ones(4, dtype=np.int16), threshold=lambda x: x * 2)
    tap = Tap(mic, got.append)
    assert tap.read() is not None and len(got) == 1 and tap.threshold(1) == 2


# ---------- inside Owen ----------
class Stt:
    def __init__(self, text: str) -> None:
        self.text = text

    def transcribe(self, audio):
        return self.text


def owen(memory, heard: str, cloud: str, service: FakeService | None, monkeypatch, **voice) -> Owen:
    o = Owen.__new__(Owen)
    o.cfg, o.memory, o.stt, o.llm = {"voice": voice}, memory, Stt(heard), FakeLLM(reply(cloud))
    o.router, o.attention, o.agent = Router(), threading.Event(), SimpleNamespace()
    o.loop = asyncio.get_running_loop()
    o.bus = SimpleNamespace(state=State.IDLE, set=lambda *a: None, level=lambda *a: None, words=lambda t: None,
                            notify=o.__dict__.setdefault("told", []).append)
    monkeypatch.setattr("owen.core.app.DATA", Path(tempfile.mkdtemp()))      # the usage count stays out of data/
    if service:
        monkeypatch.setenv(livemod.KEY, "k")
        monkeypatch.setattr(livemod, "_aiohttp_connect", service.connect)

    def record(**k):
        for _ in range(3):                     # the recorder reads the mic: every frame goes to the service too
            o._live.feed(np.ones(1280, dtype=np.int16)) if o._live else None
        return np.ones(RATE, dtype=np.float32) * 0.02
    o._record = record
    return o


async def test_owen_takes_the_live_text_and_asks_no_cloud(memory, monkeypatch):
    service = FakeService(["draw a simple line", "draw a simple line house"], "Draw a simple line house.")
    o = owen(memory, "Draw a simple line half.", "Draw a simple line graph.", service, monkeypatch)
    assert await o.listen(1) == "Draw a simple line house."
    assert o.llm.calls == [] and o.agent.also_heard == "Draw a simple line half."
    await asyncio.sleep(0.05)
    assert service.sent[-1] == "Terminate" and o._live is None


async def test_when_live_fails_the_cloud_ears_hear_it(memory, monkeypatch):
    o = owen(memory, "Search chart of luck.", "Search Jar of Love.", FakeService([], None, fail=True), monkeypatch)
    assert await o.listen(1) == "Search Jar of Love." and len(o.llm.calls) == 1


async def test_fixed_commands_and_a_yes_stay_on_the_laptop(memory, monkeypatch):
    service = FakeService(["scroll"], "Scroll town.")
    o = owen(memory, "Scroll down.", "x", service, monkeypatch)
    assert await o.listen(1) == "Scroll down."
    o2 = owen(memory, "Yes.", "x", FakeService([], "Yes."), monkeypatch, max_continuations=0)
    assert await o2.listen(1, State.CONFIRMING) == "Yes." and o2._live is None


async def test_live_off_or_no_key_changes_nothing(memory, monkeypatch):
    service = FakeService([], "x")
    o = owen(memory, "Search lofi.", "Search lo-fi.", service, monkeypatch, live_ears=False)
    assert await o.listen(1) == "Search lo-fi." and service.audio == []
    monkeypatch.delenv(livemod.KEY)
    o = owen(memory, "Search lofi.", "Search lo-fi.", None, monkeypatch)
    assert await o.listen(1) == "Search lo-fi."


async def test_a_refused_key_is_told_once_then_skipped(memory, monkeypatch):
    async def refuse(url, headers):  # noqa: ANN001, ANN202
        e = Exception("handshake")
        e.status = 402
        raise e
    service = FakeService([], None)
    service.connect = refuse
    o = owen(memory, "Search lofi.", "Search lo-fi.", service, monkeypatch)
    assert await o.listen(1) == "Search lo-fi."                       # the cloud ears heard it instead
    assert len(o.told) == 1 and "out of credit" in o.told[0] and "Control Center" in o.told[0]
    assert o._open_live(None) is None                                  # not tried again for a while