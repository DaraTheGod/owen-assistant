"""Recording an utterance (energy-based endpointing) + faster-whisper transcription."""
from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any, Callable

import numpy as np

from owen.voice.audio import FRAME, RATE, Mic, rms

log = logging.getLogger(__name__)
GPU_RETRY_S = 600          # after the graphics card ran out of memory, try it again this much later

# Things Whisper "hears" in silence or noise.
HALLUCINATIONS = {
    "", "you", "thank you", "thanks for watching", "thank you for watching", "bye", "okay",
    "so", "uh", "um", "hmm", "the end", "subscribe", "please subscribe", "thank you very much",
}


def is_hallucination(text: str) -> bool:
    t = re.sub(r"[^a-z ]", "", text.lower()).strip()
    return t in HALLUCINATIONS or len(t) < 2


# Answers the user gives to Owen's questions; never treat these as Owen's own echo.
_ANSWERS = {"yes", "yeah", "yep", "no", "nope", "ok", "okay", "sure", "cancel", "stop", "do it", "send it",
            "go ahead", "don't", "dont"}


def _words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9' ]", " ", text.lower()).split()


def is_echo(heard: str, said: str) -> bool:
    """True if what the mic heard is just Owen's own last sentence coming back from the speakers."""
    h, s = _words(heard), _words(said)
    if not h or not s or " ".join(h) in _ANSWERS:
        return False
    if said.rstrip().endswith("?") and len(h) <= 4 and h[0] in _REPLY_START:
        return False  # a short reply to Owen's own question ("Want me to open it?" -> "Open it.")
    if len(h) <= 3:                                  # a short fragment: must appear in order in what Owen said
        n = len(h)
        return any(s[i:i + n] == h for i in range(len(s) - n + 1))
    said_set = set(s)
    return sum(w in said_set for w in h) / len(h) >= 0.75


# Words a sentence doesn't end on: if the transcript stops here the user was only pausing to think.
# First words of a short reply to one of Owen's questions (commands / answers, not Owen's own phrasing).
_REPLY_START = {"open", "play", "close", "send", "do", "show", "read", "click", "search", "go", "start", "stop",
                "yes", "yeah", "yep", "no", "nope", "please", "sure", "ok", "okay", "the", "that", "this", "both",
                "first", "second", "third", "last", "next", "just", "pause", "skip", "save", "delete", "reply"}
_DANGLING = {"and", "or", "but", "so", "to", "the", "a", "an", "of", "for", "with", "in", "on", "at", "my", "your",
             "then", "also", "um", "uh", "er", "like", "because", "if", "that", "from", "into", "about",
             "open", "play", "search", "find", "send", "tell", "is", "are"}


def looks_unfinished(text: str) -> bool:
    """True if the transcript seems cut off mid-sentence ("open the", "play some songs by and")."""
    t = text.strip().lower()
    if not t:
        return False
    if t.endswith(("...", "\u2026", ",", "-")):
        return True
    w = _words(t)
    return bool(w) and w[-1] in _DANGLING


def patience(spoken_s: float, silence_s: float) -> float:
    """Quiet needed to end the turn. Short starts ("open...") get extra time: people pause to think."""
    if spoken_s < 1.2:
        return silence_s + 0.5
    if spoken_s < 2.5:
        return silence_s + 0.25
    return silence_s


def record_utterance(mic: Mic, *, silence_s: float = 1.0, max_s: float = 20.0, start_timeout_s: float = 5.0,
                     min_rms: float = 0.015, on_level: Callable[[float], None] | None = None,
                     cancel: Callable[[], bool] | None = None, end_ratio: float = 0.6,
                     complete: Callable[[np.ndarray], bool | float] | None = None,
                     check_after_s: float = 0.5, give_way: Callable[[], bool] | None = None) -> np.ndarray | None:
    """Blocking. Waits up to start_timeout_s for speech, then records until the user has been quiet long enough
    (see patience) or max_s. Soft trailing words still count as sound (end threshold = min_rms * end_ratio), so
    the end of a sentence isn't clipped. `complete` is asked once per pause whether what was said so far is already
    a whole command: True = stop now, a number = that many seconds of quiet are enough, False = keep waiting.
    `give_way` ends the waiting, but never cuts off someone who has begun to speak.
    Returns float32 audio, or None if nobody spoke."""
    frame_s = FRAME / RATE
    frames: list[np.ndarray] = []
    started = False
    quiet = 0.0
    voiced = 0.0
    asked = False
    enough: float | None = None
    t0 = time.monotonic()
    preroll: list[np.ndarray] = []
    adapt = getattr(mic, "threshold", None)
    most = min_rms
    while True:
        if cancel and cancel():
            return None
        if give_way and not started and give_way():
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
            if adapt:
                min_rms = adapt(most)
            if level >= min_rms:
                started, frames, voiced = True, list(preroll), frame_s
            elif now > start_timeout_s:
                return None
            continue
        frames.append(f)
        if level < min_rms * end_ratio:
            quiet += frame_s
        else:
            quiet, asked, enough = 0.0, False, None
            if level >= min_rms:
                voiced += frame_s
        if complete and not asked and quiet >= check_after_s and voiced >= 0.2:
            asked = True
            answer = complete(np.concatenate(frames).astype(np.float32) / 32768.0)
            if answer is True:
                break
            enough = float(answer) if answer else None
        if quiet >= (enough or patience(voiced, silence_s)) or len(frames) * frame_s >= max_s:
            break
    if on_level:
        on_level(0.0)
    audio = np.concatenate(frames).astype(np.float32) / 32768.0
    return audio if voiced >= 0.12 else None


# Primes Whisper with the words the user actually says, so names and app titles come out right.
BASE_PROMPT = ("Owen, open YouTube. Play a song on Spotify. Open Telegram and Chrome. Open my Saved Messages. "
               "Scroll down. Volume up. Open VS Code. Search for it. Click on that. Send an email.")
# Words Whisper is nudged toward (hotwords) on top of the prompt.
BASE_HOTWORDS = ["Owen", "Telegram", "Saved Messages", "YouTube", "Chrome", "Spotify"]
GPU_MODEL, CPU_MODEL = "large-v3-turbo", "small.en"  # stt_model: auto -> best model the hardware can run


def build_prompt(extra: str | list[str] | None = None) -> str:
    if isinstance(extra, list):
        extra = ", ".join(str(x) for x in extra if x)
    return f"{BASE_PROMPT} {extra.strip()}." if extra and extra.strip() else BASE_PROMPT


class STT:
    def __init__(self, model: str = "small.en", device: str = "auto", beam_size: int = 5,
                 vocabulary: str | list[str] | None = None) -> None:
        from faster_whisper import WhisperModel as Model

        def WhisperModel(name: str, **kw: object):  # noqa: ANN202, N802
            try:                                  # asking the internet for news about it cost seconds at every start
                return Model(name, local_files_only=True, **kw)
            except Exception:  # noqa: BLE001 - not downloaded yet
                return Model(name, **kw)
        self.beam_size = max(1, int(beam_size))
        self.prompt = build_prompt(vocabulary)
        extra = vocabulary if isinstance(vocabulary, list) else [w.strip() for w in (vocabulary or "").split(",")]
        self.hotwords = ", ".join(dict.fromkeys(BASE_HOTWORDS + [str(w) for w in extra if w]))
        self.model = None
        self._cpu_name = CPU_MODEL if model == "auto" else model
        self._load = WhisperModel
        self._gpu: tuple[str, float] | None = None    # the GPU model given up for now, and since when
        if device in ("auto", "cuda"):
            gpu_models = [GPU_MODEL, CPU_MODEL] if model == "auto" else [model]
            for name in gpu_models:
                try:
                    self.model = WhisperModel(name, device="cuda", compute_type="float16")
                    self._warmup()
                    log.info("whisper %s on GPU", name)
                    self._gpu_name = name
                    break
                except Exception as e:  # noqa: BLE001 - CUDA missing / download failed -> next option
                    log.warning("GPU whisper %s unavailable (%s)", name, type(e).__name__)
                    self.model = None
        if self.model is None:
            self.model = WhisperModel(self._cpu_name, device="cpu", compute_type="int8")
            log.info("whisper %s on CPU int8", self._cpu_name)

    def _warmup(self) -> None:
        segs, _ = self.model.transcribe(np.zeros(RATE, dtype=np.float32), language="en")
        list(segs)

    def _hear(self, run: Callable[[Any], str]) -> str:
        """Run a reading; when the graphics card is out of memory (other apps took it), go on on the processor for
        a while instead of going deaf, and try the card again later."""
        if self._gpu and time.monotonic() - self._gpu[1] > GPU_RETRY_S:
            name, self._gpu = self._gpu[0], None
            try:
                model = self._load(name, device="cuda", compute_type="float16")
                run(model)
                self.model = model
                log.info("whisper back on the GPU")
            except Exception as e:  # noqa: BLE001 - still no room
                log.info("GPU still busy (%s); staying on the CPU", type(e).__name__)
                self._gpu = (name, time.monotonic())
        try:
            return run(self.model)
        except RuntimeError as e:
            if "out of memory" not in str(e).lower() and "cuda" not in str(e).lower():
                raise
            log.warning("whisper: %s - going on on the CPU for now", e)
            self._gpu = (getattr(self, "_gpu_name", GPU_MODEL), time.monotonic())
            self.model = self._load(self._cpu_name, device="cpu", compute_type="int8")
            return run(self.model)

    def quick(self, audio: np.ndarray, hint: str = "") -> str:
        """A fast, strict read of a short clip: nothing it isn't sure about, and no hints it could repeat unless `hint`
        names a word to listen for."""
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        if peak < 1e-3 or len(audio) < RATE // 4:
            return ""

        def run(model: Any) -> str:
            segs, _ = model.transcribe(audio * min(30.0, 0.5 / peak), language="en", beam_size=1, vad_filter=True,
                                       condition_on_previous_text=False, without_timestamps=True, hotwords=hint or None)
            return " ".join(s.text.strip() for s in segs if s.no_speech_prob < 0.6 and s.avg_logprob > -1.0).strip()
        text = self._hear(run)
        return "" if is_hallucination(text) else text

    def transcribe(self, audio: np.ndarray) -> str:
        return self.transcribe_after(audio, "")

    def transcribe_after(self, audio: np.ndarray, earlier: str) -> str:
        """Write down one piece of a request; `earlier` is what the user said just before it, in the same breath."""
        prompt = f"{self.prompt} {earlier[-300:]}" if earlier else self.prompt
        kw = dict(language="en", beam_size=self.beam_size, vad_filter=True,
                  vad_parameters={"min_silence_duration_ms": 700, "speech_pad_ms": 300},
                  condition_on_previous_text=False, initial_prompt=prompt)

        def run(model: Any) -> str:
            try:  # bias Whisper toward the name so "Owen" isn't heard as "Omen" / "I win"
                segs, _ = model.transcribe(audio, hotwords=self.hotwords, **kw)
            except TypeError:  # older faster-whisper without hotwords
                segs, _ = model.transcribe(audio, **kw)
            return " ".join(s.text.strip() for s in segs).strip()   # segments are made here, so errors land here
        text = self._hear(run)
        return "" if is_hallucination(text) else text


class SoonSTT:
    """The speech model while it is still loading, so Owen can greet and listen before it is there."""

    def __init__(self, load: Callable[[], STT], failed: Callable[[Exception], None] | None = None) -> None:
        self._real: STT | None = None
        self._done = threading.Event()

        def work() -> None:
            try:
                self._real = load()
            except Exception as e:  # noqa: BLE001
                log.exception("the speech model didn't load")
                if failed:
                    failed(e)
            finally:
                self._done.set()
        threading.Thread(target=work, name="owen-stt", daemon=True).start()

    @property
    def ready(self) -> bool:
        return self._real is not None

    def transcribe(self, audio: np.ndarray) -> str:
        self._done.wait()
        if self._real is None:
            raise RuntimeError("no speech model")
        return self._real.transcribe(audio)

    def transcribe_after(self, audio: np.ndarray, earlier: str) -> str:
        self._done.wait()
        if self._real is None:
            raise RuntimeError("no speech model")
        return self._real.transcribe_after(audio, earlier)

    def quick(self, audio: np.ndarray, hint: str = "") -> str:
        return self._real.quick(audio, hint) if self._real is not None else ""
