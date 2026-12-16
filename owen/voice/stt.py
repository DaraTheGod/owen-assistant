"""Recording an utterance (energy-based endpointing) + faster-whisper transcription."""
from __future__ import annotations

import logging
import re
import time
from typing import Callable

import numpy as np

from owen.voice.audio import FRAME, RATE, Mic, rms

log = logging.getLogger(__name__)

# Things Whisper "hears" in silence or noise.
HALLUCINATIONS = {
    "", "you", "thank you", "thanks for watching", "thank you for watching", "bye", "okay",
    "so", "uh", "um", "hmm", "the end", "subscribe", "please subscribe", "thank you very much",
}


def is_hallucination(text: str) -> bool:
    t = re.sub(r"[^a-z ]", "", text.lower()).strip()
    return t in HALLUCINATIONS or len(t) < 2


def record_utterance(mic: Mic, *, silence_s: float = 1.0, max_s: float = 20.0, start_timeout_s: float = 5.0,
                     min_rms: float = 0.015, on_level: Callable[[float], None] | None = None,
                     cancel: Callable[[], bool] | None = None) -> np.ndarray | None:
    """Blocking. Waits up to start_timeout_s for speech, then records until silence_s of quiet or max_s.
    Returns float32 audio, or None if nobody spoke."""
    frame_s = FRAME / RATE
    frames: list[np.ndarray] = []
    started = False
    quiet = 0.0
    t0 = time.monotonic()
    preroll: list[np.ndarray] = []
    while True:
        if cancel and cancel():
            return None
        f = mic.read(timeout=0.5)
        now = time.monotonic() - t0
        if f is None:
            if not started and now > start_timeout_s:
                return None
            continue
        level = rms(f)
        if on_level:
            on_level(min(1.0, level * 6))
        if not started:
            preroll = (preroll + [f])[-4:]  # keep ~320 ms before speech onset
            if level >= min_rms:
                started, frames = True, list(preroll)
            elif now > start_timeout_s:
                return None
            continue
        frames.append(f)
        quiet = quiet + frame_s if level < min_rms else 0.0
        if quiet >= silence_s or len(frames) * frame_s >= max_s:
            break
    if on_level:
        on_level(0.0)
    audio = np.concatenate(frames).astype(np.float32) / 32768.0
    return audio if len(frames) * frame_s > silence_s + 0.25 else None


class STT:
    def __init__(self, model: str = "small.en", device: str = "auto") -> None:
        from faster_whisper import WhisperModel
        self.model = None
        if device in ("auto", "cuda"):
            try:
                self.model = WhisperModel(model, device="cuda", compute_type="float16")
                self._warmup()
                log.info("whisper %s on GPU", model)
            except Exception as e:  # noqa: BLE001 - CUDA/cuDNN missing -> CPU
                log.warning("GPU whisper unavailable (%s); using CPU", type(e).__name__)
                self.model = None
        if self.model is None:
            self.model = WhisperModel(model, device="cpu", compute_type="int8")
            log.info("whisper %s on CPU int8", model)

    def _warmup(self) -> None:
        segs, _ = self.model.transcribe(np.zeros(RATE, dtype=np.float32), language="en")
        list(segs)

    def transcribe(self, audio: np.ndarray) -> str:
        try:  # bias Whisper toward the name so "Owen" isn't heard as "Omen" / "I win"
            segs, _ = self.model.transcribe(audio, language="en", beam_size=1, vad_filter=True,
                                            condition_on_previous_text=False, hotwords="Owen")
        except TypeError:  # older faster-whisper without hotwords
            segs, _ = self.model.transcribe(audio, language="en", beam_size=1, vad_filter=True,
                                            condition_on_previous_text=False)
        text = " ".join(s.text.strip() for s in segs).strip()
        return "" if is_hallucination(text) else text
