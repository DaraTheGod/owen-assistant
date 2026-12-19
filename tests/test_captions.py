"""Captions: Owen's sentence while he speaks, the user's words while they talk, each with its own switch."""
from __future__ import annotations

import threading
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

from owen.core.app import Owen
from owen.core.settings_io import add_yaml_scalar, save_yaml_values
from owen.core.state import State, StateBus
from owen.voice import tts


async def test_each_sentence_is_his_caption_as_it_is_heard(monkeypatch):
    t = tts.TTS()
    shown: list[str] = []
    t.on_sentence = shown.append

    async def fake(text):
        return text.encode()
    monkeypatch.setattr(t, "_edge_mp3", fake)
    monkeypatch.setattr(t, "_decode", lambda b: (np.zeros(10, dtype=np.float32), 24000))
    monkeypatch.setattr(tts, "play", lambda *a: shown.append("(played)"))
    await t.speak("This is the first long sentence here. This is the second long sentence here.")
    assert shown == ["This is the first long sentence here.", "(played)",
                     "This is the second long sentence here.", "(played)"]


async def test_say_clears_his_caption_after_speaking(monkeypatch):
    o = Owen.__new__(Owen)
    bus = StateBus()
    seen: list[str] = []
    bus.on_said(seen.append)

    class Voice:
        stop_event = threading.Event()
        on_start = on_sentence = None

        async def speak(self, text):
            self.on_sentence(text)
    o.bus, o.tts, o.stopping = bus, Voice(), threading.Event()
    o.cfg = {"voice": {"echo_tail_seconds": 0}}
    import asyncio
    o._speech = asyncio.Lock()
    o.mic = SimpleNamespace(muted=threading.Event(), clear=lambda: None, on_frame=None)
    monkeypatch.setattr(Owen, "_watch_for_user", lambda self, s, t: None)
    await o.say("Done.")
    assert seen == ["Done.", ""]


def test_a_new_setting_is_added_to_an_old_config():
    old = "ui:\n  overlay: true   # glow\n  fps: 100\nvoice:\n  ptt_hotkey: ctrl+alt+o\n"
    new = add_yaml_scalar(old, ["ui", "captions_owen"], False)
    assert yaml.safe_load(new)["ui"] == {"overlay": True, "fps": 100, "captions_owen": False}
    assert "# glow" in new and new.index("captions_owen") < new.index("voice:")
    with pytest.raises(KeyError):
        add_yaml_scalar(old, ["nope", "x"], 1)


def test_a_new_setting_deeper_down_is_added_too():
    """2026-12-19: an installed config had no llm.routes.control, so the AI models page couldn't save at all."""
    old = ("llm:\n  providers:\n    openrouter:\n      api_key: ${OPENROUTER_API_KEY}\n  routes:   # by job\n"
           "    fast: a/b\n    smart: c/d\n\n  monthly_budget_usd: 5\nvoice:\n  x: 1\n")
    new = add_yaml_scalar(old, ["llm", "routes", "control"], "meta/muse-ember-1.1")
    cfg = yaml.safe_load(new)
    assert cfg["llm"]["routes"] == {"fast": "a/b", "smart": "c/d", "control": "meta/muse-ember-1.1"}
    assert cfg["llm"]["monthly_budget_usd"] == 5 and "${OPENROUTER_API_KEY}" in new
    with pytest.raises(KeyError):
        add_yaml_scalar(old, ["llm", "routes", "fast", "x"], 1)      # fast is a value, not a section


def test_saving_falls_back_to_adding(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text("ui:\r\n  overlay: true\r\nvoice:\r\n  ptt_hotkey: x\r\n", encoding="utf-8")
    save_yaml_values(f, {("ui", "overlay"): False, ("ui", "captions_you"): False, ("voice", "live_ears"): True})
    cfg = yaml.safe_load(f.read_text(encoding="utf-8"))
    assert cfg == {"ui": {"overlay": False, "captions_you": False}, "voice": {"ptt_hotkey": "x", "live_ears": True}}
