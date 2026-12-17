"""Hearing "Owen" while a song or video is playing.

A video talks without a pause, so waiting for silence means waiting for the video. Instead the laptop's Whisper reads
the last few seconds again and again, looking only for the name. The moment it is there the sound is paused, and the rest
of the sentence is recorded in a quiet room. Nothing leaves the laptop here."""
from __future__ import annotations

import logging
import re
import time
from collections import deque
from typing import Any, Callable

import numpy as np

log = logging.getLogger(__name__)
WINDOW_S = 2.6            # the name and the first words after it
EVERY_S = 0.7             # between looks
NAME = re.compile(r"\b(?:(?:hey|hi|ok|okay|hello|yo),?\s+)?ow[ea]n\b[\s,.!?:;-]*", re.I)
# Called, not mentioned: at the start of a sentence, after "hey", or followed by a pause. Not "he was owen money".
CALLED = re.compile(r"(?:^|[.?!,;:-]\s*|\b(?:hey|hi|ok|okay|hello|yo)\s+)ow[ea]n\b|\bow[ea]n[,.!?:;]", re.I)

SOUNDS_LIKE = re.compile(r"\bow(?:e|es|ed|ing|n|ns|ned|ner|ners)\b", re.I)


def after_name(text: str) -> str | None:
    """'... and then he said. Owen, next song.' -> 'next song.'; None without the name."""
    m = NAME.search(text or "")
    return text[m.end():].strip() if m else None


def wait_for_name(mic: Any, stt: Any, found: Callable[[], None], cancel: Callable[[], bool], still_on: Callable[[], bool],
                  min_rms: float = 0.01, on_level: Callable[[float], None] | None = None) -> np.ndarray | None:
    """Blocking. Returns the recording from the name on, or None when cancelled or the sound has ended.
    `found` is called as soon as the name is heard (it pauses the sound)."""
    from owen.voice.stt import FRAME, RATE, record_utterance, rms
    frame_s = FRAME / RATE
    last: deque[np.ndarray] = deque(maxlen=int(WINDOW_S / frame_s))
    next_look = next_ask = 0.0
    heard_s = 0.0
    while not cancel():
        now = time.monotonic()
        if now > next_ask:
            next_ask = now + 2.0
            if not still_on():
                return None
        f = mic.read(timeout=0.5)
        if f is None:
            continue
        last.append(f)
        level = rms(f)
        if on_level:
            on_level(min(1.0, level * 6))
        heard_s += frame_s if level >= min_rms * 0.6 else 0.0
        if now < next_look or heard_s < 0.3:
            continue
        heard_s = 0.0
        start = time.monotonic()
        audio = np.concatenate(last).astype(np.float32) / 32768.0
        text = stt.quick(audio, hint="Owen")
        took = time.monotonic() - start
        next_look = time.monotonic() + max(EVERY_S, 2 * took)      # a slow machine looks less often
        if not CALLED.search(text):
            continue
        second = stt.quick(audio)                 # read again without the hint: was it "owing" or "own"?
        if SOUNDS_LIKE.search(second) and not NAME.search(second):
            continue
        log.info("heard the name over the sound: %r", text)
        found()
        before = np.concatenate(last).astype(np.float32) / 32768.0
        rest = record_utterance(mic, silence_s=0.8, max_s=12, start_timeout_s=1.2, min_rms=min_rms, cancel=cancel)
        return before if rest is None else np.concatenate([before, rest])
    return None
