"""Each spoken request logs where its time went, from the user's last word to Owen's first sound."""
from __future__ import annotations

import numpy as np

from owen.core.timing import Turn, trailing_quiet


def test_trailing_quiet_measures_the_wait_after_the_last_word() -> None:
    speech = np.full(16000 * 2, 0.1, dtype=np.float32)           # 2 s of sound
    quiet = np.zeros(int(16000 * 1.2), dtype=np.float32)          # then 1.2 s of quiet
    assert abs(trailing_quiet(np.concatenate([speech, quiet]), 0.006) - 1.2) < 0.02
    assert trailing_quiet(speech, 0.006) == 0.0


def test_the_line_names_each_step_and_the_total() -> None:
    t = Turn(spoke_s=18.3, stopped=100.0)
    t.mark("recorded", 101.2)
    t.mark("laptop", 101.0)          # done during the pause: costs no waiting
    t.mark("ears", 103.1)
    t.mark("heard", 103.1)
    t.mark("answer", 104.8)
    t.mark("voice", 105.4)
    spans = dict(t.spans())
    assert spans["wait"] == 1.2 or abs(spans["wait"] - 1.2) < 1e-9
    assert spans["laptop text"] == 0.0
    assert abs(spans["cloud ears"] - 1.9) < 1e-9
    assert abs(t.total() - 5.4) < 1e-9
    line = t.line()
    assert line.startswith("timing: wait 1.2 s, laptop text 0.0 s, cloud ears 1.9 s, brain 1.7 s, voice 0.6 s")
    assert "= 5.4 s after you stopped (spoke 18.3 s)" in line
    assert "check" not in line       # a step that took no time is left out


def test_missing_steps_are_skipped() -> None:
    t = Turn(stopped=10.0)
    t.mark("recorded", 10.8)
    t.mark("answer", 11.5)           # a fixed command: no cloud ears
    assert [label for label, _ in t.spans()] == ["wait", "brain"]
