"""Text to speech: edge-tts (natural, online) with pyttsx3 (offline) fallback."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import threading
from pathlib import Path
from typing import Callable

import numpy as np

from owen.voice.audio import play

log = logging.getLogger(__name__)


def sentences(text: str) -> list[str]:
    """Split into pieces worth speaking on their own, so the first one can start at once."""
    out: list[str] = []
    for part in re.split(r"(?<=[.!?…])\s+", text.strip()):
        if out and (len(out[-1]) < 25 or len(part) < 12):
            out[-1] += " " + part
        elif part:
            out.append(part)
    return out


def trim_end(samples: np.ndarray, rate: int, keep: float = 0.12) -> np.ndarray:
    """Without the long silence the voice service puts at the end: he is done talking sooner, so he listens sooner."""
    loud = np.flatnonzero(np.abs(samples) > 0.004)
    return samples[:min(len(samples), int(loud[-1]) + int(rate * keep))] if len(loud) else samples


class TTS:
    def __init__(self, voice: str = "en-GB-RyanNeural", rate: str = "+0%", device: int | str | None = None,
                 on_level: Callable[[float], None] | None = None, store: Path | None = None) -> None:
        self.store = store                         # fixed phrases and the next greeting, so they need no internet
        self.voice, self.rate, self.device, self.on_level = voice, rate, device, on_level
        self.stop_event = threading.Event()
        self.on_start: Callable[[np.ndarray, int, float], None] | None = None   # what is playing, and when
        self.on_sentence: Callable[[str], None] | None = None   # the sentence about to be heard (his caption)
        self._kept: dict[str, bytes] = {}          # short phrases he says often ("On it.") start at once

    def _caption(self, text: str) -> None:
        if self.on_sentence:
            try:
                self.on_sentence(text)
            except Exception:  # noqa: BLE001 - a caption must never stop the voice
                log.exception("caption")

    async def _edge_mp3(self, text: str) -> bytes:
        if self.has(text):
            return self._kept[text]
        import edge_tts
        com = edge_tts.Communicate(text, self.voice, rate=self.rate)
        buf = bytearray()
        async for chunk in com.stream():
            if chunk.get("type") == "audio":
                buf.extend(chunk["data"])
        if not buf:
            raise RuntimeError("edge-tts returned no audio")
        if len(text) <= 40 and len(self._kept) < 60:
            self._kept[text] = bytes(buf)
        return bytes(buf)

    @staticmethod
    def _decode(mp3: bytes) -> tuple[np.ndarray, int]:
        import miniaudio
        d = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.FLOAT32, nchannels=1, sample_rate=24000)
        return np.frombuffer(d.samples, dtype=np.float32), d.sample_rate

    def _pyttsx3(self, text: str) -> None:
        import pyttsx3
        eng = pyttsx3.init()
        for v in eng.getProperty("voices"):
            if "en" in (v.id or "").lower() and ("gb" in v.id.lower() or "george" in (v.name or "").lower()):
                eng.setProperty("voice", v.id)
                break
        eng.say(text)
        eng.runAndWait()

    async def keep_ready(self, phrases: tuple[str, ...] | list[str]) -> None:
        """Fetch short phrases beforehand, so they come out the moment they are needed."""
        for p in phrases:
            try:
                await self.keep(p)
            except Exception as e:  # noqa: BLE001 - offline: he will beep instead
                log.info("phrases not prepared: %s", type(e).__name__)
                return

    def _file(self, text: str) -> Path | None:
        name = hashlib.sha1(f"{self.voice}|{self.rate}|{text}".encode()).hexdigest()[:20]
        return self.store / f"{name}.mp3" if self.store else None

    async def keep(self, text: str) -> None:
        """Have the sound of this ready, also after a restart."""
        f = self._file(text)
        if self.has(text) and (f is None or f.exists()):
            return
        mp3 = await asyncio.wait_for(self._edge_mp3(text), timeout=15)
        if f:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(mp3)

    def has(self, text: str) -> bool:
        """Is its sound here already?"""
        if text not in self._kept:
            f = self._file(text)
            if f is None or len(text) > 300 or not f.exists():
                return False
            self._kept[text] = f.read_bytes()
        return True

    def forget(self, text: str) -> None:
        """A greeting is used once."""
        self._kept.pop(text, None)
        if f := self._file(text):
            f.unlink(missing_ok=True)

    async def speak(self, text: str) -> None:
        """Speak and return when finished or stopped. The next sentence is prepared while one is playing."""
        parts = sentences(text)
        if not parts:
            return
        self.stop_event.clear()
        jobs = [asyncio.create_task(asyncio.wait_for(self._edge_mp3(p), timeout=15)) for p in parts]
        i, heard = 0, 0                  # heard: sentences (partly) played already - never said twice
        try:
            for i, job in enumerate(jobs):
                samples, rate = await asyncio.to_thread(self._decode, await job)
                if self.stop_event.is_set():
                    return
                if i == len(jobs) - 1:
                    samples = trim_end(samples, rate)
                heard = i + 1
                self._caption(parts[i])
                await asyncio.to_thread(play, samples, rate, self.device, self.on_level, self.stop_event,
                                        self.on_start)
                if self.stop_event.is_set():
                    return
        except Exception as e:  # noqa: BLE001 - offline fallback
            log.warning("edge-tts failed (%s); using offline voice", type(e).__name__)
            if rest := " ".join(parts[heard:]):
                self._caption(rest)
                await asyncio.to_thread(self._pyttsx3, rest)
        finally:
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
