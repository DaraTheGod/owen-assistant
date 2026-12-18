"""When the graphics card runs out of memory, Whisper goes on on the processor instead of Owen going deaf."""
from types import SimpleNamespace

import numpy as np
import pytest

from owen.voice import stt


class Model:
    def __init__(self, name: str, fail: bool = False) -> None:
        self.name, self.fail = name, fail

    def transcribe(self, audio, **kw):
        if self.fail:
            raise RuntimeError("CUDA failed with error out of memory")
        return iter([SimpleNamespace(text=f" heard on {self.name}", no_speech_prob=0.0, avg_logprob=-0.1)]), None


def make(gpu_fails: bool) -> tuple[stt.STT, list]:
    loads: list = []
    s = object.__new__(stt.STT)
    s.beam_size, s.prompt, s.hotwords = 1, "", ""
    s._cpu_name, s._gpu_name, s._gpu = "small", "turbo", None

    def load(name, device, compute_type):
        loads.append(device)
        return Model(device, fail=device == "cuda" and gpu_fails)
    s._load = load
    s.model = Model("cuda", fail=True)
    return s, loads


def test_out_of_memory_goes_on_on_the_cpu(monkeypatch) -> None:
    s, loads = make(gpu_fails=True)
    audio = np.full(stt.RATE, 0.1, dtype=np.float32)
    assert s.quick(audio) == "heard on cpu" and loads == ["cpu"]
    assert s.transcribe(audio) == "heard on cpu" and loads == ["cpu"]      # stays there for now
    monkeypatch.setattr(stt.time, "monotonic", lambda: 10**9)              # much later: the card is tried again
    assert s.transcribe(audio) == "heard on cpu" and loads == ["cpu", "cuda"]


def test_back_on_the_gpu_when_there_is_room(monkeypatch) -> None:
    s, loads = make(gpu_fails=False)
    s.model = Model("cpu")
    s._gpu = ("turbo", 0.0)
    monkeypatch.setattr(stt.time, "monotonic", lambda: 10**9)
    assert s.transcribe(np.zeros(stt.RATE, dtype=np.float32)) == "heard on cuda" and loads == ["cuda"]


def test_other_errors_still_show() -> None:
    s, _ = make(gpu_fails=True)
    s.model = SimpleNamespace(transcribe=lambda audio, **kw: (_ for _ in ()).throw(ValueError("bad audio")))
    with pytest.raises(ValueError):
        s.transcribe(np.zeros(stt.RATE, dtype=np.float32))
