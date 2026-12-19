"""One thing the user asked for. Several can be worked on at the same time, each with its own list of tools used.

`CURRENT` follows the work into every task and thread it starts, so a tool knows which request it belongs to."""
from __future__ import annotations

import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Request:
    text: str = ""
    tools: list[tuple[str, dict]] = field(default_factory=list)
    detached: bool = False            # goes on in the background; the user is already talking about something else
    busy: bool = False                # asking the user something right now: not the moment to go to the background
    said: bool = False                # told the user already that it is on it
    started: float = field(default_factory=time.monotonic)
    work: Any = None                  # the asyncio task
    looks: int = 0                    # screenshots the screen operator sent to a model for this request (its budget)
    # What Owen opened for this request. Clearing or deleting its own work there needs no "yes".
    windows: set[int] = field(default_factory=set)            # whole windows
    made: set[tuple[int, str]] = field(default_factory=set)   # (window, page title): a tab in a window that was open


CURRENT: ContextVar[Request | None] = ContextVar("owen_request", default=None)


def in_background() -> bool:
    req = CURRENT.get()
    return req is not None and req.detached
