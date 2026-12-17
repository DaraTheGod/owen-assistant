"""Hearing with context, talking over Owen, quick turn ends - no microphone, speakers or network."""
from __future__ import annotations

import asyncio

import numpy as np
import pytest

from owen.core.app import Owen
from owen.core.config import upgrade
from owen.core.state import State
from owen.llm.client import LLMClient
from owen.llm.router import Router
from owen.voice import ears, tts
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
    o.router = Router()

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
    assert await o.listen(1) == "Search Jar of Love."
    assert "What shall I play" in o.llm.calls[0][1][0]["content"]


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
