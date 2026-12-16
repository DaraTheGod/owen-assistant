"""Better English listening: don't cut the user off, keep listening on a dangling word, prime Whisper."""
from __future__ import annotations

import numpy as np

from owen.voice import stt
from owen.voice.audio import FRAME
from owen.voice.stt import BASE_PROMPT, build_prompt, looks_unfinished, patience, record_utterance


class FakeMic:
    """Yields frames at the given RMS levels, then silence."""

    def __init__(self, levels: list[float]) -> None:
        self.levels = list(levels)

    def read(self, timeout: float = 0.5) -> np.ndarray:
        lvl = self.levels.pop(0) if self.levels else 0.0
        return np.full(FRAME, lvl, dtype=np.float32)

    def clear(self) -> None:
        pass


def frames(seconds: float) -> int:
    return max(1, round(seconds * stt.RATE / FRAME))


def test_looks_unfinished() -> None:
    assert looks_unfinished("open the")
    assert looks_unfinished("play some music and")
    assert looks_unfinished("search for um")
    assert looks_unfinished("open Telegram,")
    assert looks_unfinished("send it to...")
    assert not looks_unfinished("open YouTube")
    assert not looks_unfinished("volume up.")
    assert not looks_unfinished("")


def test_patience_gives_short_starts_more_time() -> None:
    assert patience(0.5, 1.3) > patience(2.0, 1.3) > patience(4.0, 1.3) == 1.3


def test_build_prompt() -> None:
    assert build_prompt(None) == BASE_PROMPT
    assert build_prompt([]) == BASE_PROMPT
    assert build_prompt(["Dara", "Canva"]).endswith("Dara, Canva.")
    assert build_prompt("Figma").endswith("Figma.")


def test_soft_trailing_word_not_clipped() -> None:
    # 3 s of speech, then a soft word (between end and start thresholds) after a short gap, then silence.
    loud, soft = 0.05, 0.012  # min_rms 0.015, end threshold 0.009
    levels = [loud] * frames(3.0) + [0.0] * frames(0.6) + [soft] * frames(0.5) + [0.0] * frames(3.0)
    audio = record_utterance(FakeMic(levels), silence_s=1.0, max_s=20, min_rms=0.015)
    assert audio is not None
    assert len(audio) >= (frames(3.0) + frames(0.6) + frames(0.5)) * FRAME


def test_short_start_waits_longer() -> None:
    # "open..." (0.6 s), a 1.2 s thinking pause, then "YouTube" - must stay one utterance.
    levels = [0.05] * frames(0.6) + [0.0] * frames(1.2) + [0.05] * frames(0.6) + [0.0] * frames(3.0)
    audio = record_utterance(FakeMic(levels), silence_s=1.0, max_s=20, min_rms=0.015)
    assert audio is not None
    assert len(audio) >= (frames(0.6) * 2 + frames(1.2)) * FRAME


def test_no_speech_returns_none() -> None:
    assert record_utterance(FakeMic([0.0] * 200), start_timeout_s=0.3, min_rms=0.015) is None
