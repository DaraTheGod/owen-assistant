"""Only one thread reads windows (UI Automation) at a time.

Two that read a page which was still loading hung for good, each waiting for Chrome (2026-12-18, the ad guard and a search)."""
from __future__ import annotations

import functools
import threading
from typing import Any, Callable, TypeVar

F = TypeVar("F", bound=Callable[..., Any])
ANSWER_MS = 6000                                  # a window that doesn't answer for this long is given up on
_reading = threading.RLock()


def one_reader(fn: F) -> F:
    @functools.wraps(fn)
    def alone(*a: Any, **k: Any) -> Any:
        with _reading:
            return fn(*a, **k)
    return alone  # type: ignore[return-value]
