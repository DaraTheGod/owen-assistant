"""Calling Owen in many ways, hearing a soft voice, and a start that doesn't wait for the speech model."""
from __future__ import annotations

import asyncio
import threading
import time
from types import SimpleNamespace as N

import numpy as np
import pytest

from owen.core import phrases
from owen.core.app import Owen, may_be_for_me, split_wake
from owen.voice import aec, stt, tts
from owen.voice.audio import FRAME, quiet_limit
from owen.voice.ears import nothing_in_common
from tests.conftest import FakeLLM, reply
from tests.test_many_at_once import owen as talker

# Real sentences from the log, most of them ignored before.
@pytest.mark.parametrize("heard, rest", [
    ("Hey, Oban.", ""), ("Omen.", ""), ("or when.", ""), ("I will win", ""),
    ("Open. Open. Open. Do you hear me? Open. Do you hear me?", ""), ("Owen, Owen, Owen, do you hear me?", ""),
    ("Hello do you hear me?", ""), ("Wake up, wake up", ""), ("Talk to me bro", ""), ("Are you there?", ""),
    ("Wake up and play some music", "play some music"), ("Hey Olen, what's the time", "what's the time"),
    ("What time is it, Owen?", "What time is it,"), ("Can you open Spotify Owen", "Can you open Spotify"),
    ("Owen, can you hear the music", "can you hear the music"),
    # not for him
    ("Well then.", None), ("It's Thursday.", None), ("Do you remember when we had time?", None),
    ("Wake up to a new kind of coffee every single morning", None), ("Not heavy", None),
    ("Often I wonder about it", None), ("One thing is good.", None), ("On the other hand", None)])
def test_ways_to_call_him(heard, rest):
    assert split_wake(heard) == rest


def test_only_likely_sentences_are_judged_by_a_model():
    for yes in ("Open Spotify and play a song.", "but can you play a song?", "search for cambodia news", "please help me with this"):
        assert may_be_for_me(yes)
    for no in ("It's Thursday.", "But I'll put it back.", "school in the", "Don't forget to subscribe to our channel",
               "Hey, you know, saw Pedrick. I let off Pedrick."):
        assert not may_be_for_me(no)


def test_a_command_without_the_name_works_long_after_the_last_talk(memory, monkeypatch):
    """17:22 "Open Spotify and play a song." was ignored because the last talk was over 90 seconds ago."""
    def idle(says: str, verdict: str) -> tuple:
        o = Owen.__new__(Owen)
        o.cfg, o.memory, o.llm = {"voice": {"cloud_ears": False}}, memory, FakeLLM(reply(verdict))
        o.stopping, o.ptt, o.mic_muted, o.attention = (threading.Event() for _ in range(4))
        o.hush, o.router, o.routines, o.last_talk_end = N(enabled=False), N(match=lambda t: None), None, float("-inf")
        o.mic, o.agent = N(), N()
        o.stt = N(transcribe=lambda a: (o.stopping.set(), says)[1])
        o._report_level, o._track_level = lambda: None, lambda x: None
        monkeypatch.setattr(stt, "record_utterance", lambda *a, **k: np.ones(16000, dtype=np.float32))
        o.loop = asyncio.new_event_loop()
        t = threading.Thread(target=o.loop.run_forever, daemon=True)
        t.start()
        try:
            return o._spoken_wake(), len(o.llm.calls)
        finally:
            o.loop.call_soon_threadsafe(o.loop.stop)
            t.join(2)
    assert idle("Open Spotify and play a song.", "YES") == ("Open Spotify and play a song.", 1)
    assert idle("Open your mind and play along with us", "NO") == (None, 1)
    assert idle("It's Thursday.", "YES") == (None, 0)                 # never leaves the laptop


# ---------------------------------------------------------------- loudness
def test_a_quiet_room_hears_a_soft_voice():
    assert quiet_limit([0.0005] * 50, 0.01) == pytest.approx(0.0035)
    assert quiet_limit([0.002] * 50, 0.01) == pytest.approx(0.008)
    assert quiet_limit([0.006] * 50, 0.01) == 0.01 and quiet_limit([], 0.01) == 0.01


def test_soft_speech_is_recorded():
    soft, still = np.full(FRAME, 200, dtype=np.int16), np.zeros(FRAME, dtype=np.int16)       # 0.006: under the old limit

    def record(**extra):
        frames = iter([still] * 14 + [soft] * 10 + [still] * 40)
        levels: list[float] = []

        def read(timeout=0):
            f = next(frames, None)
            levels.append(0.0 if f is None else float(np.abs(f).mean()) / 32768)
            return f
        mic = N(read=read, **({"threshold": lambda most: quiet_limit(levels, most)} if extra else {}))
        return stt.record_utterance(mic, min_rms=0.01, start_timeout_s=0.05)
    assert record(adapt=True) is not None and record() is None


# ---------------------------------------------------------------- two ears that disagree
def test_nothing_in_common():
    assert nothing_in_common("Click a, open a, your mouse click.", "I'm going to try to do it too.")
    assert not nothing_in_common("Search Jar of Love", "Search chart of luck") and not nothing_in_common("stop", "")


async def test_room_talk_is_not_carried_out(memory, monkeypatch):
    done = []

    async def work(text):
        done.append(text)
        return "ok"
    for verdict, want in (("NO", []), ("YES", ["Click a, open a, your mouse click."])):
        done.clear()
        o = talker(memory, ["Click a, open a, your mouse click."], work, monkeypatch)
        o.llm, o.agent = FakeLLM(reply(verdict)), N(also_heard="I'm going to try to do it too.")
        o._answer_call = lambda called: asyncio.sleep(0)
        await asyncio.wait_for(o.conversation(), 10)
        assert done == want


# ---------------------------------------------------------------- the start
def test_resample_keeps_the_sound():
    t = np.arange(24000) / 24000
    x = np.sin(2 * np.pi * 440 * t).astype(np.float32)
    y = aec.resample(x, 24000)
    want = np.sin(2 * np.pi * 440 * np.arange(16000) / 16000)
    assert len(y) == 16000 and y.dtype == np.float32 and np.abs(y - want).max() < 0.01
    assert aec.resample(x, 16000) is not None and len(aec.resample(np.zeros(0, dtype=np.float32), 24000)) == 0


def test_nothing_heavy_is_imported_for_the_first_word():
    import subprocess
    import sys
    code = ("import sys; from owen.voice import aec, tts, audio; import numpy as np; "
            "b = aec.BargeIn(0.01); b.ref.begin(np.zeros(2400), 24000, 0.0); sys.exit('scipy' in sys.modules)")
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


async def test_the_next_greeting_is_ready_without_internet(tmp_path, memory):
    async def edge(text):
        return text.encode()
    t = tts.TTS(store=tmp_path / "voice")
    t._edge_mp3 = edge
    text = await phrases.hello(FakeLLM(reply("There you are.")), memory, "", tmp_path / "g.json", later=True)
    await t.keep(text)
    phrases.save_next_hello(tmp_path / "next.json", text)
    later = tts.TTS(store=tmp_path / "voice")                          # after a restart, offline
    assert phrases.next_hello(tmp_path / "next.json") == "There you are." and later.has("There you are.")
    assert await later._edge_mp3("There you are.") == b"There you are."
    later.forget("There you are.")
    assert not tts.TTS(store=tmp_path / "voice").has("There you are.") and phrases.next_hello(tmp_path / "no.json") == ""


async def test_he_listens_before_the_speech_model_is_there(memory):
    gate = threading.Event()

    def load():
        gate.wait(5)
        return N(transcribe=lambda a: "late", quick=lambda a, h: "late")
    soon = stt.SoonSTT(load)
    assert not soon.ready and soon.quick(np.zeros(10)) == ""
    o = Owen.__new__(Owen)
    o.cfg, o.memory, o.stt, o.llm, o.agent = {"voice": {}}, memory, soon, FakeLLM(reply("Open YouTube.")), N()
    o.attention, o.bus = threading.Event(), N(set=lambda *a: None, level=lambda *a: None)
    o._record = lambda complete=None, **k: np.ones(16000, dtype=np.float32) * 0.02
    assert await o.listen(1) == "Open YouTube."
    gate.set()
    for _ in range(50):
        if soon.ready:
            break
        time.sleep(0.01)
    assert soon.transcribe(np.zeros(10)) == "late"


def test_a_model_that_does_not_load_is_reported():
    told = []

    def broken():
        raise OSError("no model")
    soon = stt.SoonSTT(broken, told.append)
    with pytest.raises(RuntimeError):
        soon.transcribe(np.zeros(10))
    assert isinstance(told[0], OSError)