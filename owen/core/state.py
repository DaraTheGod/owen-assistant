"""Assistant state and a tiny thread-safe bus the UI listens to."""
from __future__ import annotations

import logging
import threading
from enum import Enum
from typing import Callable

log = logging.getLogger(__name__)


class State(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    CONFIRMING = "CONFIRMING"
    ERROR = "ERROR"


class StateBus:
    """Core code calls set()/level()/notify(); UI code subscribes.

    Listeners run on the caller's thread, so UI listeners must hop to the
    GUI thread themselves (the Qt bridge does this with signals).
    """

    def __init__(self) -> None:
        self._state = State.IDLE
        self._lock = threading.Lock()
        self._state_fns: list[Callable[[State], None]] = []
        self._level_fns: list[Callable[[float], None]] = []
        self._notify_fns: list[Callable[[str], None]] = []
        self._words_fns: list[Callable[[str], None]] = []
        self._said_fns: list[Callable[[str], None]] = []

    @property
    def state(self) -> State:
        return self._state

    def on_state(self, fn: Callable[[State], None]) -> None:
        self._state_fns.append(fn)

    def on_level(self, fn: Callable[[float], None]) -> None:
        self._level_fns.append(fn)

    def on_notify(self, fn: Callable[[str], None]) -> None:
        self._notify_fns.append(fn)

    def on_words(self, fn: Callable[[str], None]) -> None:
        self._words_fns.append(fn)

    def words(self, text: str) -> None:
        """What the user has said so far in this request, shown live while they talk ("" clears it)."""
        self._emit(self._words_fns, text)

    def on_said(self, fn: Callable[[str], None]) -> None:
        self._said_fns.append(fn)

    def said(self, text: str) -> None:
        """The sentence Owen is speaking now, shown as his caption ("" clears it)."""
        self._emit(self._said_fns, text)

    def set(self, state: State) -> None:
        with self._lock:
            if state == self._state:
                return
            self._state = state
        log.debug("state -> %s", state.value)
        self._emit(self._state_fns, state)

    def level(self, value: float) -> None:
        self._emit(self._level_fns, value)

    def notify(self, text: str) -> None:
        self._emit(self._notify_fns, text)

    @staticmethod
    def _emit(fns: list, arg) -> None:
        for fn in fns:
            try:
                fn(arg)
            except Exception:  # a broken listener must never break the core
                log.exception("state listener failed")
