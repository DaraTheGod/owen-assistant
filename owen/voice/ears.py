"""Careful listening: a cloud model hears the recording itself, knowing what is going on.

Whisper (on the laptop) is instant but guesses from sound alone: "jar of love" became "chart of luck".
This model also gets the situation - the app in front, the last few sentences, names the user uses - so it can
choose the words that make sense. If it is slow or offline, Whisper's text is used.
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import re
import wave
from typing import Any

import numpy as np

from owen.llm.client import text_of

log = logging.getLogger(__name__)

RATE = 16000
PROMPT = """You are the ears of {name}, a voice assistant on a laptop. Write down exactly what the user says in the audio, in English.
The speaker has an accent and a cheap laptop microphone, with noise in the room. When a word is unclear, choose the one that sounds like it AND makes sense as something to say to the assistant in this situation (a song or video title, an app, a person, a button).
The situation only helps with names and unclear words. People change the subject all the time: if you hear "some news", write "some news", also when the talk was about something else.
Never answer, translate, explain or complete the sentence. Keep names and titles as they are normally written. If nobody speaks clearly, write only: NONE

Situation:
{situation}"""


def wav_b64(audio: np.ndarray) -> str:
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if 0 < peak < 0.5:                             # a quiet laptop mic: bring it up to a normal level
        audio = audio * min(20.0, 0.5 / peak)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    return base64.b64encode(buf.getvalue()).decode("ascii")


_SMALL = frozenset("a an the to for of in on at is it i you me my can could would please so and oh well uh um owen hey ok okay "
                   "do does just now that this".split())


def differs(a: str, b: str) -> bool:
    """Do the two hearings differ in a word that carries meaning ('news' / 'something new')?"""
    def words(t: str) -> set[str]:
        return set(re.findall(r"[a-z0-9']+", t.lower())) - _SMALL
    return words(a) != words(b)


def nothing_in_common(a: str, b: str) -> bool:
    """Two hearings without one shared word: then neither is worth much (another language, someone else's talk, a video)."""
    def words(t: str) -> set[str]:
        return set(re.findall(r"[a-z0-9']+", t.lower())) - _SMALL
    return bool(words(a)) and bool(words(b)) and not words(a) & words(b)


def _norm(t: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", t.lower()))


def same_words(a: str, b: str) -> bool:
    """The same sentence, give or take a few words (one may be the end of the other)."""
    from difflib import SequenceMatcher
    x, y = _norm(a), _norm(b)
    if not x or not y:
        return False
    short, long_ = sorted((x, y), key=len)
    return SequenceMatcher(None, x, y).ratio() >= 0.85 or (len(short.split()) >= 5 and short in long_)


def copied(better: str, laptop: str, situation: str) -> bool:
    """The cloud wrote down an earlier sentence from the situation, not the audio: the laptop heard something else
    altogether. (2026-12-19: room talk 'The chat will be locked, you know.' came back as the owner's request from 15 s
    before, and it was answered twice.)"""
    if len(_norm(better).split()) < 5:
        return False
    said = [line.split(":", 1)[1] for line in situation.splitlines() if line.startswith("User said:")]
    return any(same_words(better, s) for s in said) and not same_words(better, laptop) and \
        _overlap(better, laptop) < 0.5


def _overlap(a: str, b: str) -> float:
    x, y = set(_norm(a).split()) - _SMALL, set(_norm(b).split()) - _SMALL
    return len(x & y) / max(1, min(len(x), len(y))) if x and y else 0.0


def clean(text: str) -> str:
    t = " ".join((text or "").split()).strip().strip('"“”').strip()
    return "" if re.fullmatch(r"\W*none\W*", t, re.I) else t


MAX_SECONDS = 70                                    # longest recording the cloud is asked about


def patience(seconds: float) -> float:
    """How long to wait for the cloud: a long request takes longer to send and to hear (3 s for a short one,
    ~6 s for 20 s of speech, at most 10 s)."""
    return min(10.0, 3.0 + 0.15 * max(0.0, seconds))


async def hear(llm: Any, audio: np.ndarray, situation: str, *, name: str = "Owen",
               timeout: float | None = None) -> str | None:
    """What was said, '' for no speech, or None when the cloud can't help (use Whisper's text)."""
    if not (0.15 * RATE <= len(audio) <= MAX_SECONDS * RATE):
        return None
    if timeout is None:
        timeout = patience(len(audio) / RATE)
    messages = [
        {"role": "system", "content": PROMPT.format(name=name, situation=situation or "nothing special")},
        {"role": "user", "content": [
            {"type": "input_audio", "input_audio": {"data": wav_b64(audio), "format": "wav"}}]}]
    try:
        res = await asyncio.wait_for(llm.chat("ears", messages, essential=False), timeout=timeout)
    except Exception as e:  # noqa: BLE001 - hearing must never break: fall back to the laptop
        log.info("cloud hearing unavailable (%s)", type(e).__name__)
        return None
    text = clean(text_of(res))
    # A 2-second clip can't hold 60 words: that is the model talking, not the user.
    if len(text.split()) > 6 + 5 * len(audio) / RATE:
        return None
    return text
