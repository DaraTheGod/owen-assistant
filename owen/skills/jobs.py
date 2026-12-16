"""Background jobs: list, cancel and read the result of long tasks (coding agent, builds)."""
from __future__ import annotations

from owen.core.tasks import TaskManager, human_duration
from owen.skills.base import Tool, tool


def make_tools(jobs: TaskManager) -> list[Tool]:
    def list_tasks() -> str:
        all_jobs = jobs.list()
        if not all_jobs:
            return "No background tasks."
        lines = []
        for j in all_jobs[-8:]:
            lines.append(f"#{j.id} {j.title}: {j.status} ({human_duration(j.age())})")
        return "\n".join(lines)

    def cancel_task(task_id: int | None = None) -> str:
        if task_id is None:
            n = jobs.cancel()
            return f"Cancelled {n} task{'s' if n != 1 else ''}." if n else "Nothing is running."
        job = jobs.get(int(task_id))
        if not job:
            return f"There's no task #{task_id}."
        if job.status != "running":
            return f"Task #{job.id} already {job.status}."
        jobs.cancel(job.id)
        return f"Cancelled {job.title}."

    def task_result(task_id: int | None = None) -> str:
        if task_id is not None:
            job = jobs.get(int(task_id))
        else:
            finished = [j for j in jobs.list() if j.status != "running"]
            job = finished[-1] if finished else None
        if not job:
            return "No finished task to report on."
        if job.status == "running":
            return f"{job.title} is still running ({human_duration(job.age())} so far)."
        return f"{job.title} ({job.status}):\n{job.result or 'no output.'}"

    return [
        tool("list_tasks", "List background tasks (coding jobs, builds) and their status.")(list_tasks),
        tool("cancel_task", "Cancel a running background task by number, or all when no number is given.",
             {"task_id": {"type": "integer"}})(cancel_task),
        tool("task_result", "Full result of a finished background task; the latest one when no number is given. "
             "Use when the user asks for the summary after a task is announced.",
             {"task_id": {"type": "integer"}})(task_result),
    ]


def setup(context: dict) -> list[Tool]:
    jobs = context.get("jobs")
    return make_tools(jobs) if jobs else []
