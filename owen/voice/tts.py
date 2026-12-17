"""Text to speech: edge-tts (natural, online) with pyttsx3 (offline) fallback."""
from __future__ import annotations

import asyncio
import logging
import re
import threading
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
                 on_level: Callable[[float], None] | None = None) -> None:
        self.voice, self.rate, self.device, self.on_level = voice, rate, device, on_level
        self.stop_event = threading.Event()
        self.on_start: Callable[[np.ndarray, int, float], None] | None = None   # what is playing, and when
        self._kept: dict[str, bytes] = {}          # short phrases he says often ("On it.") start at once

    async def _edge_mp3(self, text: str) -> bytes:
        if text in self._kept:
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
                await asyncio.wait_for(self._edge_mp3(p), timeout=15)
            except Exception as e:  # noqa: BLE001 - offline: he will beep instead
                log.info("phrases not prepared: %s", type(e).__name__)
                return

    def has(self, text: str) -> bool:
        return text in self._kept

    async def speak(self, text: str) -> None:
        """Speak and return when finished or stopped. The next sentence is prepared while one is playing."""
        parts = sentences(text)
        if not parts:
            return
        self.stop_event.clear()
        jobs = [asyncio.create_task(asyncio.wait_for(self._edge_mp3(p), timeout=15)) for p in parts]
        i = 0
        try:
            for i, job in enumerate(jobs):
                samples, rate = await asyncio.to_thread(self._decode, await job)
                if self.stop_event.is_set():
                    return
                if i == len(jobs) - 1:
                    samples = trim_end(samples, rate)
                await asyncio.to_thread(play, samples, rate, self.device, self.on_level, self.stop_event,
                                        self.on_start)
                if self.stop_event.is_set():
                    return
        except Exception as e:  # noqa: BLE001 - offline fallback
            log.warning("edge-tts failed (%s); using offline voice", type(e).__name__)
            await asyncio.to_thread(self._pyttsx3, " ".join(parts[i:]))
        finally:
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
