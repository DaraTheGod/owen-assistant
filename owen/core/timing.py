"""Where the time of one spoken request goes, from the moment the user stops talking to Owen's first sound.

One line per request in owen.log, e.g.
  timing: wait 1.2 s, laptop text 0.0 s, cloud ears 1.9 s, brain 1.7 s, voice 0.6 s = 5.4 s after you stopped (spoke 18.3 s)
Steps that ran during the pause (before the previous step ended) count as 0 s: they cost no waiting."""
from __future__ import annotations

import time

import numpy as np

STEPS = (("recorded", "wait"), ("laptop", "laptop text"), ("ears", "cloud ears"), ("heard", "check"),
         ("answer", "brain"), ("voice", "voice"))
FRAME = 160                                         # 10 ms at 16 kHz


def trailing_quiet(audio: np.ndarray, level: float, rate: int = 16000) -> float:
    """Seconds of quiet at the end of a recording: how long Owen waited to be sure the user had finished."""
    n = len(audio)
    end = n
    while end >= FRAME and float(np.sqrt(np.mean(np.square(audio[end - FRAME:end])))) < level:
        end -= FRAME
    return (n - end) / rate


class Turn:
    """Marks for one request. `mark` keeps the latest time for a step (a later pause may redo it)."""

    def __init__(self, spoke_s: float = 0.0, stopped: float | None = None) -> None:
        self.spoke_s = spoke_s
        self.marks: dict[str, float] = {"stopped": stopped if stopped is not None else time.monotonic()}
        self.done = False

    def mark(self, step: str, at: float | None = None) -> None:
        self.marks[step] = time.monotonic() if at is None else at

    def spans(self) -> list[tuple[str, float]]:
        out, last = [], self.marks["stopped"]
        for step, label in STEPS:
            if step not in self.marks:
                continue
            t = self.marks[step]
            out.append((label, max(0.0, t - last)))
            last = max(last, t)
        return out

    def total(self) -> float:
        ends = [self.marks[s] for s, _ in STEPS if s in self.marks]
        return max(ends) - self.marks["stopped"] if ends else 0.0

    def line(self) -> str:
        parts = ", ".join(f"{label} {s:.1f} s" for label, s in self.spans() if label != "check" or s >= 0.05)
        return f"timing: {parts} = {self.total():.1f} s after you stopped (spoke {self.spoke_s:.1f} s)"
