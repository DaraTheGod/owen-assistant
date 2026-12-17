"""do_task: hand a whole goal to the worker (see _worker.py), in front of the user or in the background."""
from __future__ import annotations

import logging
import time
from typing import Any

from owen.skills._worker import Worker
from owen.skills.base import tool

log = logging.getLogger(__name__)
RESUME_SECONDS = 1800                             # an answer, an addition or a change continues the same task


async def run_task(context: dict, goal: str, about: str = "", answer: str = "") -> str:
    from owen.llm.client import AllModelsFailed, BudgetExceeded
    waiting = context.get("task_open")            # (worker, when it asked)
    if answer and waiting and time.monotonic() - waiting[1] < RESUME_SECONDS:
        worker: Any = waiting[0]
    else:
        if answer:
            about = f"{about}\nThe owner added: {answer}".strip()
            answer = ""
        worker = Worker(context, goal, about)
    context["task_open"] = None
    context["in_task"] = True
    try:
        result = await worker.run(answer)
    except BudgetExceeded:
        return "I've hit this month's AI budget, so I had to stop there." + worker.so_far()
    except AllModelsFailed as e:
        log.error("task: no model: %s", e)
        return "I lost the connection to my models and stopped there." + worker.so_far()
    finally:
        context["in_task"] = False
    context["task_open"] = (worker, time.monotonic())      # people add things bit by bit: keep what it knows
    return result


def setup(context: dict) -> list:
    @tool("do_task",
          "Get a whole task done on your own: makes a plan, uses every tool (files, web, apps, screen, code), checks the result "
          "and reports back. For anything that needs more than one kind of step, makes something (a document, a list, a folder, a "
          "comparison), or where the user names a result and not the way. Examples: 'find three good laptops and put them in a "
          "Word file', 'tidy my desktop', 'get my project running and fix it'.",
          {"type": "object", "properties": {
              "goal": {"type": "string", "description": "The complete goal: the result the user wants and every detail they gave"},
              "about": {"type": "string", "description": "What 'it', 'that' or 'the second one' mean, and other facts from the "
                        "conversation that matter"},
              "answer": {"type": "string", "description": "The user's answer to its question, or what they now add or change about the task you just did "
                         "('also add internet, 20', 'put it on my desktop instead'). It remembers that task, so give only this"},
              "background": {"type": "boolean", "description": "true for long work without the screen, so the user can keep talking"}},
           "required": ["goal"]})
    async def do_task(goal: str, about: str = "", answer: str = "", background: bool = False) -> str:
        if not context.get("llm"):
            return "I need the language model for that."
        jobs = context.get("jobs")
        if background and jobs is not None:
            job = jobs.start(goal[:60], lambda: run_task(context, goal, about, answer))
            return f"Working on it in the background (task {job.id}). I'll tell you when it's done."
        return await run_task(context, goal, about, answer)

    return [do_task]
