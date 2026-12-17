"""Noticing "stop" said over Owen, also when the voice is too soft for the loudness check.

The echo canceller reports "maybe someone is talking"; the laptop's Whisper then reads those two seconds. "Stop" or
his name cuts him off. Nothing here leaves the laptop."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

from owen.voice.stt import _words

log = logging.getLogger(__name__)

_STOP = {"stop", "enough", "quiet", "silence", "shut", "cancel"}
_FILLER = {"owen", "hey", "ok", "okay", "please", "be", "up", "it", "that", "that's", "thats", "now", "no", "just",
           "wait", "talking", "reading", "speaking", "you", "can", "oh", "i", "said", "the"}


def is_stop(text: str) -> bool:
    """"Stop", "stop stop stop", "okay Owen, that's enough" - and nothing else asked for."""
    w = _words(text)
    return bool(w) and len(w) <= 12 and any(x in _STOP for x in w) and all(x in _STOP or x in _FILLER for x in w)


def calls_him(heard: str, saying: str) -> bool:
    """"Stop" or "Owen", and not because Owen says it himself. Other words don't count here: what is left of his own
    voice can be read as odd words. (Anything said at a normal loudness is noticed without reading it.)"""
    own = set(_words(saying))
    return any((x in _STOP or x == "owen") and x not in own for x in _words(heard))


class Listener:
    """Give it the echo canceller after every mic frame; calls `cut` once somebody is really talking."""

    EVERY = 0.35              # seconds between checks

    def __init__(self, barge: Any, stt: Any, saying: str, cut: Callable[[str], None]) -> None:
        self.barge, self.stt, self.saying, self.cut = barge, stt, saying, cut
        self._busy = threading.Event()
        self._last = 0.0
        self.done = False

    def frame(self) -> None:
        now = time.monotonic()
        if self.done or self._busy.is_set() or not self.barge.maybe or now - self._last < self.EVERY:
            return
        self._last = now
        self._busy.set()
        threading.Thread(target=self._check, args=(self.barge.heard(2.0),), daemon=True).start()

    def _check(self, audio) -> None:  # noqa: ANN001
        try:
            text = self.stt.quick(audio)
            if text and not self.done and calls_him(text, self.saying):
                self.done = True
                self.cut(text)
        except Exception:  # noqa: BLE001 - only a helper; the loudness check still works
            log.exception("interrupt check")
            self.done = True
        finally:
            self._busy.clear()
