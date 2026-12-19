"""do_task: hand a whole goal to the worker (see _worker.py), in front of the user or in the background."""
from __future__ import annotations

import logging
import re
import time
from contextvars import ContextVar
from typing import Any

from owen.skills._worker import Worker
from owen.skills.base import tool

log = logging.getLogger(__name__)
RESUME_SECONDS = 1800                             # an answer, an addition or a change continues the same task
KEPT = 4                                          # so many finished tasks can still be added to
IN_TASK: ContextVar[bool] = ContextVar("owen_in_task", default=False)      # true for everything a worker starts


def _earlier(context: dict, goal: str) -> Any:
    """The worker that an addition belongs to: the one whose goal sounds most like it, else the latest."""
    now = time.monotonic()
    kept = [k for k in context.get("tasks_open") or [] if now - k[1] < RESUME_SECONDS]
    words = set(re.findall(r"\w{4,}", goal.lower()))
    best = max(kept, key=lambda k: (len(words & set(re.findall(r"\w{4,}", k[0].goal.lower()))), k[1]), default=None)
    if best:
        context["tasks_open"] = [k for k in kept if k is not best]
    return best[0] if best else None


async def run_task(context: dict, goal: str, about: str = "", answer: str = "") -> str:
    from owen.llm.client import AllModelsFailed, BudgetExceeded
    worker: Any = _earlier(context, goal) if answer else None
    if worker is None:
        if answer:
            about = f"{about}\nThe owner added: {answer}".strip()
            answer = ""
        worker = Worker(context, goal, about)
    token = IN_TASK.set(True)
    try:
        result = await worker.run(answer)
    except BudgetExceeded:
        return "I've hit this month's AI budget, so I had to stop there." + worker.so_far()
    except AllModelsFailed as e:
        log.error("task: no model: %s", e)
        return "I lost the connection to my models and stopped there." + worker.so_far()
    finally:
        IN_TASK.reset(token)
    from owen.memory import lessons
    if not worker.question and (worker.screen_fails or lessons.worth_learning(len(worker.evidence), result)):
        # what went wrong or took long: remember how to do it better next time
        steps = [" ".join(e.split())[:160] for e in worker.evidence]
        lessons.learn_later(context.get("llm"), goal, steps, result)
    # people add things bit by bit: keep what it knows
    context["tasks_open"] = [*(context.get("tasks_open") or []), (worker, time.monotonic())][-KEPT:]
    return result


def setup(context: dict) -> list:
    @tool("do_task",
          "Get a whole task done on your own: makes a plan, uses every tool (files, web, apps, screen, code), checks the result "
          "and reports back. For anything that needs more than one kind of step, makes something (a document, a list, a folder, a "
          "comparison), or where the user names a result and not the way. Examples: 'find three good laptops and put them in a "
          "Word file', 'tidy my desktop', 'get my project running and fix it'. Several separate goals in one request: call do_task "
          "once per goal in the same answer; they run at the same time (and a big goal splits itself into helpers).",
          {"type": "object", "properties": {
              "goal": {"type": "string", "description": "The complete goal: the result the user wants and every detail they gave"},
              "about": {"type": "string", "description": "What 'it', 'that' or 'the second one' mean, and other facts from the "
                        "conversation that matter"},
              "answer": {"type": "string", "description": "The user's answer to its question, or what they now add or change about the task you just did "
                         "('also add internet, 20', 'put it on my desktop instead'). It remembers that task, so give only this"}},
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
