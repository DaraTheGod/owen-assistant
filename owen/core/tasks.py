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


# ---------------------------------------------------------------- background jobs

@dataclass
class BgTask:
    id: int
    title: str
    status: str = "running"          # running | done | failed | cancelled
    started: float = field(default_factory=time.time)
    finished: float | None = None
    result: str = ""
    task: asyncio.Task | None = field(default=None, repr=False)

    def age(self) -> float:
        return (self.finished or time.time()) - self.started


class TaskManager:
    """Runs long jobs (coding agent, builds, watches) as asyncio tasks.

    When a job ends the bus publishes "task_done" with id, title, status and result,
    so Owen can announce it once it is idle."""

    def __init__(self, events: EventBus, keep: int = 20) -> None:
        self.events = events
        self.jobs: dict[int, BgTask] = {}
        self._ids = itertools.count(1)
        self._keep = keep

    def start(self, title: str, factory) -> BgTask:
        """factory: a no-arg callable returning a coroutine that resolves to a short result string."""
        job = BgTask(next(self._ids), title.strip() or "task")
        job.task = asyncio.get_running_loop().create_task(self._run(job, factory))
        self.jobs[job.id] = job
        self._trim()
        return job

    def adopt(self, title: str, work: asyncio.Task) -> BgTask:
        """List work that is already running. Whoever handed it over reports the result itself."""
        job = BgTask(next(self._ids), title.strip() or "task", task=work)

        def ended(t: asyncio.Task) -> None:
            job.finished = time.time()
            if t.cancelled():
                job.status = "cancelled"
            elif t.exception():
                job.status, job.result = "failed", type(t.exception()).__name__
            else:
                job.status, job.result = "done", str(t.result() or "").strip()
        work.add_done_callback(ended)
        self.jobs[job.id] = job
        self._trim()
        return job

    async def _run(self, job: BgTask, factory) -> None:
        try:
            out = await factory()
            job.status, job.result = "done", str(out or "").strip()
        except asyncio.CancelledError:
            job.status, job.result = "cancelled", ""
            job.finished = time.time()
            return
        except Exception as e:  # report, never crash the loop
            job.status, job.result = "failed", f"{type(e).__name__}: {e}"[:300]
        job.finished = time.time()
        await self.events.publish("task_done", id=job.id, title=job.title,
                                  status=job.status, result=job.result)

    def list(self, running_only: bool = False) -> list[BgTask]:
        jobs = sorted(self.jobs.values(), key=lambda j: j.started)
        return [j for j in jobs if j.status == "running"] if running_only else jobs

    def get(self, job_id: int) -> BgTask | None:
        return self.jobs.get(job_id)

    def cancel(self, job_id: int | None = None) -> int:
        """Cancel one running job, or all of them when job_id is None."""
        targets = [self.jobs.get(job_id)] if job_id is not None else list(self.jobs.values())
        n = 0
        for j in targets:
            if j and j.status == "running" and j.task:
                j.task.cancel()
                j.status = "cancelled"
                n += 1
        return n

    def _trim(self) -> None:
        old = [j for j in self.list() if j.status != "running"]
        for j in old[: max(0, len(self.jobs) - self._keep)]:
            self.jobs.pop(j.id, None)
