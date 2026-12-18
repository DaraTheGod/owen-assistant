"""A small tool-using helper agent with its own instructions (used when a routine or a learned skill is recorded)."""
from __future__ import annotations

import copy
from typing import Any

from owen.skills._worker import EXCLUDED, _NoMemory
from owen.skills.base import ToolRegistry

MAX_CALLS = 15


def make_step_agent(context: dict, system_text: str) -> Any:
    from owen.llm.agent import Agent

    class StepAgent(Agent):
        names_jobs = False                    # a routine's steps run quietly

        def _system(self) -> dict:
            return {"role": "system", "content": system_text}

        def _out_of_steps(self, messages: list[dict]) -> str:
            last = next((m for m in reversed(messages) if m.get("role") == "tool"), None)
            seen = str((last or {}).get("content", "")).splitlines()[0:1]
            return f"I'm stuck at: {seen[0][:120] if seen else 'the first action'}"

    reg = ToolRegistry()
    for name, t in (getattr(context.get("tools"), "tools", {}) or {}).items():
        if name not in EXCLUDED:
            reg.add(t)
    cfg = copy.deepcopy(context.get("cfg") or {})
    cfg.setdefault("agent", {})["max_tool_steps"] = MAX_CALLS
    return StepAgent(context["llm"], reg, _NoMemory(), cfg, confirm=context.get("confirm"), notify=context.get("notify"))


async def say(context: dict, text: str) -> None:
    notify = context.get("notify")
    if notify is not None:
        await notify(text)
    else:
        print(f"owen> {text}", flush=True)


def declined(messages: list[dict]) -> bool:
    return any(m.get("role") == "tool" and "did not confirm" in str(m.get("content", "")).lower() for m in messages)
