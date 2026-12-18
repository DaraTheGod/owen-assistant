"""One spoken request heard piece by piece while the user is still talking.

At each pause the recorder hands over everything recorded so far; only the part after the last cut is new. The laptop
writes that part down (fast, on the GPU) and, when asked, the cloud ears hear it too, with the earlier pieces as
context. When the user stops, only the last piece is left, so a 40 s request is ready about as fast as a 4 s one.
Before, every pause re-read the whole recording and sent all of it to the cloud again."""
from __future__ import annotations

import asyncio
import threading
from concurrent.futures import Future
from typing import Callable

import numpy as np

RATE = 16000
MIN_PIECE = int(0.3 * RATE)          # shorter than this waits for the next pause


class Pieces:
    def __init__(self, transcribe: Callable[[np.ndarray, str], str],
                 hear: Callable[[np.ndarray, str, str], Future | None] | None = None,
                 on_text: Callable[[str], None] | None = None) -> None:
        self._transcribe, self._hear, self._on_text = transcribe, hear, on_text
        self.cut = 0                                  # samples already written down
        self.texts: list[str] = []                    # the laptop's text, one per piece
        self.cloud: list[Future | None] = []          # the cloud's text in the making, one per piece
        self._lock = threading.Lock()

    def text(self, n: int | None = None) -> str:
        return " ".join(t for t in self.texts[:n] if t)

    def add(self, audio: np.ndarray) -> str:
        """Called with the whole recording so far (it only grows): writes down what is new. The text so far."""
        with self._lock:
            new = audio[self.cut:]
            if len(new) < MIN_PIECE:
                return self.text()
            earlier = self.text()
            said = self._transcribe(new, earlier)
            self.cut = len(audio)
            self.texts.append(said)
            self.cloud.append(self._hear(new, earlier, said) if self._hear and said else None)
            now = self.text()
        if said and self._on_text:
            self._on_text(now)
        return now

    async def better(self, n: int | None = None) -> str | None:
        """The cloud's version of the first n pieces (all by default): its text where it heard a piece, the laptop's
        where it couldn't. None when it heard none of them (then the laptop's text is all there is)."""
        n = len(self.texts) if n is None else n
        out, heard = [], False
        for said, job in zip(self.texts[:n], self.cloud[:n]):
            got = None
            if job is not None:
                try:
                    got = await asyncio.wrap_future(job)
                except Exception:  # noqa: BLE001 - hearing must never break: use the laptop's text
                    got = None
            if got is None:
                out.append(said)
            else:
                heard = True
                out.append(got)                       # "" = the cloud heard no speech in that piece
        return " ".join(t for t in out if t) if heard else None
