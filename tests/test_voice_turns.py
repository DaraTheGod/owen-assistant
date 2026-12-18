"""Hearing with context, talking over Owen, quick turn ends - no microphone, speakers or network."""
from __future__ import annotations

from types import SimpleNamespace

import asyncio
import threading

import numpy as np
import pytest

from owen.core.app import Owen
from owen.core.config import upgrade
from owen.core.state import State
from owen.llm.client import LLMClient
from owen.llm.router import Router
from owen.voice import ears, interrupt, tts
from owen.voice.aec import RATE, BargeIn
from owen.voice.audio import FRAME
from tests.conftest import FakeLLM, reply

RNG = np.random.default_rng(3)


def talk(seconds: float, level: float, seed: int) -> np.ndarray:
    """Speech-like noise: syllables with pauses."""
    r = np.random.default_rng(seed)
    n = int(seconds * RATE)
    x = np.convolve(r.normal(size=n), np.ones(6) / 6, "same")
    x *= np.repeat(r.random(n // 2000 + 1) > 0.25, 2000)[:n]
    return (x * level / np.sqrt(np.mean(x ** 2))).astype(np.float32)


def scene(echo: float, user: float, barge: BargeIn | None = None) -> tuple[float | None, BargeIn]:
    """Owen talks 6 s; the user starts at 4 s. Returns when the user was noticed."""
    said = talk(6, 0.1, 1)
    room = np.zeros(2400, dtype=np.float32)
    room[[1500, 1700, 2100]] = [1.0, 0.4, 0.2]
    heard = np.convolve(said, room)[:len(said)]
    mic = heard * (echo / (np.sqrt(np.mean(heard ** 2)) + 1e-9)) + RNG.normal(0, 0.002, len(said)).astype(np.float32)
    if user:
        mic[4 * RATE:] += talk(2, user, 2)
    b = barge or BargeIn(0.01)
    b.reset()
    b.ref.begin(said, RATE, 100.0)
    for i in range(0, len(mic) - FRAME, FRAME):
        if b.feed(mic[i:i + FRAME], 100.0 + i / RATE):
            return i / RATE, b
    return None, b


@pytest.mark.parametrize("echo", [0.0, 0.005, 0.05])       # headset, quiet laptop speakers, loud speakers
def test_own_voice_never_interrupts_but_the_user_does(echo):
    assert scene(echo, 0.0)[0] is None
    when, _ = scene(echo, 0.05)
    assert when is not None and 4.0 <= when < 5.0


def test_first_words_are_kept():
    _, b = scene(0.0, 0.05)
    assert np.sqrt(np.mean(b.heard(0.3) ** 2)) > 0.01


# ---------------------------------------------------------------- ears
def test_clean_and_wav():
    assert ears.clean(' "Search Jar of Love." ') == "Search Jar of Love." and ears.clean("NONE.") == ""
    assert len(ears.wav_b64(np.zeros(1600, dtype=np.float32))) > 100


async def test_hear_gets_the_recording_and_the_situation():
    llm = FakeLLM(reply("Search Jar of Love."))
    assert await ears.hear(llm, np.ones(RATE, dtype=np.float32) * 0.01, "Window in front: YouTube") == "Search Jar of Love."
    route, messages, _ = llm.calls[0]
    assert route == "ears" and "YouTube" in messages[0]["content"]
    assert messages[1]["content"][0]["type"] == "input_audio"


async def test_hear_falls_back_when_offline_or_rambling():
    class Down:
        async def chat(self, *a, **k):
            raise RuntimeError
    a = np.ones(RATE, dtype=np.float32) * 0.01
    assert await ears.hear(Down(), a, "") is None
    assert await ears.hear(FakeLLM(reply("word " * 60)), a, "") is None


def test_ears_never_fall_back_to_a_deaf_model():
    c = LLMClient({"providers": {}, "routes": {"fast": "a"}, "fallback": ["text/only"]})
    assert "text/only" not in c.chain("ears") and len(c.chain("ears")) == 2 and "text/only" in c.chain("fast")


# ---------------------------------------------------------------- app
class Stt:
    def __init__(self, text: str) -> None:
        self.text = text

    def transcribe(self, audio):
        return self.text


def owen(memory, heard: str, better: str, **voice) -> Owen:
    o = Owen.__new__(Owen)
    o.cfg, o.memory, o.stt, o.llm = {"voice": voice}, memory, Stt(heard), FakeLLM(reply(better))
    o.router, o.attention = Router(), threading.Event()

    class Bus:
        state = State.IDLE
        set = level = staticmethod(lambda *a: None)
    o.bus = Bus()
    o._record = lambda **k: np.ones(RATE, dtype=np.float32) * 0.02
    return o


async def test_listen_uses_the_better_ear(memory):
    memory.add_turn("user", "Open YouTube.")
    memory.add_turn("assistant", "YouTube's open. What shall I play?")
    o = owen(memory, "Search chart of luck.", "Search Jar of Love.")
    o.agent = SimpleNamespace()
    assert await o.listen(1) == "Search Jar of Love."
    assert "What shall I play" in o.llm.calls[0][1][0]["content"] and o.agent.also_heard == "Search chart of luck."


async def test_simple_commands_and_laptop_only_mode_stay_local(memory):
    for o in (owen(memory, "Scroll down.", "x"), owen(memory, "Search lofi.", "x", cloud_ears=False)):
        assert await o.listen(1) == o.stt.text and o.llm.calls == []


async def test_a_yes_is_never_taken_from_a_model(memory):
    o = owen(memory, "Hmm the", "Yes.", max_continuations=0)
    assert await o.listen(1, State.CONFIRMING) == "Hmm the" and o.llm.calls == []


def test_whole_command_ends_the_turn_early(memory):
    a = np.zeros(RATE, dtype=np.float32)
    assert owen(memory, "Scroll down.", "")._whole_command(a) and owen(memory, "Yes.", "")._whole_command(a)
    assert not owen(memory, "Yes and then open", "")._whole_command(a)
    assert not owen(memory, "Search for", "")._whole_command(a)


# ---------------------------------------------------------------- speaking
def test_sentences():
    assert tts.sentences("Loud and clear, I can hear you well. What do you need from me today? Ok.") == [
        "Loud and clear, I can hear you well.", "What do you need from me today? Ok."]
    assert tts.sentences("  ") == []


async def test_stop_skips_the_remaining_sentences(monkeypatch):
    played: list = []
    t = tts.TTS()

    async def fake(text):
        return text.encode()
    monkeypatch.setattr(t, "_edge_mp3", fake)
    monkeypatch.setattr(t, "_decode", lambda b: (np.zeros(10, dtype=np.float32), 24000))

    def play(*a):
        played.append(1)
        t.stop_event.set()
    monkeypatch.setattr(tts, "play", play)
    await t.speak("This is the first long sentence here. This is the second long sentence here.")
    assert played == [1]


def test_old_defaults_move_forward_but_choices_stay():
    cfg = {"llm": {"routes": {"fast": "qwen/qwen4-35b-a3b", "vision": "my/own"}}, "voice": {"silence_seconds": 2.0}}
    upgrade(cfg)
    assert cfg["llm"]["routes"]["fast"] == "meta/muse-ember-1.1"
    assert cfg["llm"]["routes"]["vision"] == "my/own" and cfg["voice"]["silence_seconds"] == 2.0


async def test_hotkey_stops_the_work(memory):
    class Stop:
        called = False

        def set(self):
            Stop.called = True
    o = owen(memory, "", "")
    o.bus.state = State.THINKING
    o.tts = type("T", (), {"stop_event": Stop()})()
    o.mic_muted = type("M", (), {"is_set": staticmethod(lambda: False)})()
    o.loop = asyncio.get_running_loop()
    o._work = asyncio.create_task(asyncio.sleep(30))
    o.push_to_talk()
    with pytest.raises(asyncio.CancelledError):
        await o._work
    assert Stop.called


# ---------------------------------------------------------------- stopping Owen
@pytest.mark.parametrize("text, yes", [
    ("Stop.", True), ("Stop stop stop stop stop.", True), ("Okay Owen, that's enough.", True), ("Be quiet please", True),
    ("Stop the music", False), ("cancel my timer", False), ("okay", False), ("", False), ("Don't stop", False)])
def test_is_stop(text, yes):
    assert interrupt.is_stop(text) is yes


def test_only_a_call_from_the_user_counts():
    said = "You're on the Activity page for the past hour. You've spent thirteen cents, mostly on one app."
    assert interrupt.calls_him("Stop.", said) and interrupt.calls_him("Okay, stop", said) and interrupt.calls_him("Owen?", said)
    for own in ("the activity page for the past", "In the pulse, I'll use my third", "Yes, you owe me a", ""):
        assert not interrupt.calls_him(own, said)
    assert not interrupt.calls_him("stop", "Say stop when you want me to be quiet.")


def test_a_soft_voice_is_read_and_cuts_him_off():
    import time
    heard, cut = iter(["", "the activity page", "stop stop"]), []

    class Quiet:
        maybe = True

        def heard(self, s):
            return np.ones(RATE, dtype=np.float32) * 0.005

    class Reader:
        def quick(self, audio):
            return next(heard)
    li = interrupt.Listener(Quiet(), Reader(), "This is the activity page.", cut.append)
    li.EVERY = 0.0
    for _ in range(200):
        li.frame()
        time.sleep(0.005)
        if cut:
            break
    li.frame()
    assert cut == ["stop stop"] and li.done


def test_soft_voice_is_noticed_but_echo_alone_is_not():
    def maybe(user):
        seen = []

        class Spy(BargeIn):
            def feed(self, frame, t):
                out = super().feed(frame, t)
                seen.append(self.maybe)
                return False and out
        scene(0.02, user, Spy(0.01))
        return sum(seen[-25:])
    assert maybe(0.012) > 3 * max(1, maybe(0.0))


async def test_stop_while_working_ends_the_work(memory):
    import threading
    from types import SimpleNamespace as N
    o = owen(memory, "Stop.", "x")
    o.loop, o._recording, o.mic_muted = asyncio.get_running_loop(), False, threading.Event()
    frames = iter([np.full(FRAME, 1500, dtype=np.int16)] * 8 + [np.zeros(FRAME, dtype=np.int16)] * 200)
    o.mic = N(muted=threading.Event(), read=lambda timeout=0: next(frames))
    o.stt.quick = lambda a: "Stop."
    o._work = asyncio.create_task(asyncio.sleep(30))
    await asyncio.wait_for(asyncio.to_thread(o._hear_stop, threading.Event()), 5)
    with pytest.raises(asyncio.CancelledError):
        await o._work


async def test_hearing_starts_during_the_pause(memory):
    """The careful hearing is already done when the pause ends. If the user goes on, only the new words are heard
    (with the first part as context), and the first part is kept."""
    from types import SimpleNamespace as N
    for tail, want_calls in ((0.0, 1), (0.05, 2)):
        o = owen(memory, "Search chart of luck.", "Search Jar of Love.")
        o.stt.transcribe = lambda audio: "Search chart of luck." if len(audio) >= RATE else "Live."
        o.llm = FakeLLM(reply("Search Jar of Love."), reply("Live version."))
        o.loop, seen = asyncio.get_running_loop(), []
        o.agent = N(prefetch=seen.append)
        spoken = np.ones(RATE, dtype=np.float32) * 0.02

        def record(complete, **k):
            assert complete(spoken) == 1.2
            return np.concatenate([spoken, np.full(FRAME * 4, tail, dtype=np.float32)])
        o._record = record
        text = await o.listen(1)
        assert len(o.llm.calls) == want_calls and seen == ["Search chart of luck."]
        if want_calls == 1:
            assert text == "Search Jar of Love."
        else:
            assert text == "Search Jar of Love. Live version."
            situation = o.llm.calls[1][1][0]["content"]
            assert "Earlier in this same request the user said: Search chart of luck." in situation


def test_a_finished_sentence_waits_less():
    from owen.voice.stt import record_utterance

    def frames_used(answer):
        loud, still = np.full(FRAME, 1500, dtype=np.int16), np.zeros(FRAME, dtype=np.int16)
        n = [0]

        class M:
            def read(self, timeout=0):
                n[0] += 1
                return loud if n[0] <= 20 else still
        record_utterance(M(), min_rms=0.01, complete=lambda a: answer)
        return n[0] - 20
    assert frames_used(True) < frames_used(0.8) < frames_used(False)


def test_two_hearings_that_differ_are_noticed() -> None:
    from owen.voice.ears import differs
    assert differs("So, can you help me find something new?", "So, can you help me find some news?")
    assert not differs("Open YouTube, please.", "open YouTube")


async def test_the_brain_sees_both_hearings_once(tmp_path) -> None:
    from owen.llm.agent import Agent
    from owen.memory.store import MemoryStore
    from owen.skills.base import ToolRegistry
    from tests.conftest import FakeLLM, reply
    llm = FakeLLM(reply("Here is the news."), reply("Sure."))
    agent = Agent(llm, ToolRegistry(), MemoryStore(tmp_path / "m.db"), {})
    agent.also_heard = "find some news"
    await agent.respond("find something new")
    await agent.respond("thanks")
    assert "find some news" in llm.calls[0][1][0]["content"]
    assert "heard in two ways" not in llm.calls[1][1][0]["content"]
