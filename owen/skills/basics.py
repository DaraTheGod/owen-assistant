"""Phase 1 tools: time/date and LLM spending."""
from __future__ import annotations

import datetime as dt

from owen.skills.base import Tool, tool


@tool("get_datetime", "Get the current local date and time.")
def get_datetime() -> str:
    return dt.datetime.now().strftime("%A %d %B %Y, %H:%M")


def setup(context: dict) -> list[Tool]:
    llm = context.get("llm")
    tools = [get_datetime]
    if llm is not None:
        def spending() -> str:
            spent = llm.month_spend()
            budget = llm.cfg.get("monthly_budget_usd", 0)
            return f"Spent ${spent:.4f} on AI models this month, of a ${budget} budget."
        tools.append(Tool("get_spending", "How much has been spent on AI model calls this month.",
                          {"type": "object", "properties": {}, "required": []}, spending))
    return tools
