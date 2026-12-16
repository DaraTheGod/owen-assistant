"""Timers and reminders as asyncio tasks. When one is due, the bus publishes "reminder"."""
from __future__ import annotations

import asyncio
import itertools
import time
from dataclasses import dataclass, field

from owen.core.events import EventBus


@dataclass
class Timer:
    id: int
    label: str
    due: float
    task: asyncio.Task | None = field(default=None, repr=False)

    def remaining(self) -> float:
        return max(0.0, self.due - time.time())


def human_duration(seconds: float) -> str:
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h} hour{'s' * (h != 1)}")
    if m:
        parts.append(f"{m} minute{'s' * (m != 1)}")
    if sec and not h:
        parts.append(f"{sec} second{'s' * (sec != 1)}")
    return " and ".join(parts) or "0 seconds"


class TaskScheduler:
    def __init__(self, events: EventBus) -> None:
        self.events = events
        self.timers: dict[int, Timer] = {}
        self._ids = itertools.count(1)

    def add(self, seconds: float, label: str = "") -> Timer:
        t = Timer(next(self._ids), label.strip(), time.time() + seconds)
        t.task = asyncio.get_running_loop().create_task(self._run(t, seconds))
        self.timers[t.id] = t
        return t

    async def _run(self, t: Timer, seconds: float) -> None:
        try:
            await asyncio.sleep(seconds)
        except asyncio.CancelledError:
            return
        self.timers.pop(t.id, None)
        await self.events.publish("reminder", label=t.label, timer_id=t.id)

    def list(self) -> list[Timer]:
        return sorted(self.timers.values(), key=lambda t: t.due)

    def cancel(self, timer_id: int | None = None) -> int:
        """Cancel one timer, or all of them when timer_id is None. Returns how many were cancelled."""
        ids = [timer_id] if timer_id is not None else list(self.timers)
        n = 0
        for i in ids:
            t = self.timers.pop(i, None)
            if t and t.task:
                t.task.cancel()
                n += 1
        return n
