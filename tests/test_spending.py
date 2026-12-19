"""What the AI costs, today and this month, and per request (2026-12-19: one drawing took 3.3 M tokens unseen)."""
from __future__ import annotations

import datetime as dt
import logging
from types import SimpleNamespace as N

from owen.core.request import CURRENT, Request, log_spend
from owen.llm.client import LLMClient
from owen.llm.usage import spending, tokens


def _row(ts: str, route: str, p: int, c: int, cost: float) -> dict:
    return {"ts": ts, "month": ts[:7], "route": route, "prompt_tokens": p, "completion_tokens": c, "cost_usd": cost}


def test_today_and_this_month_by_kind_of_work():
    rows = [_row("2026-12-19T13:10:00", "control", 3_300_000, 30_000, 0.155),
            _row("2026-12-19T13:11:00", "fast", 700_000, 9_000, 0.02),
            _row("2026-12-02T09:00:00", "fast", 1000, 100, 0.001),
            _row("2026-11-30T09:00:00", "fast", 5000, 100, 0.5)]           # last month: not counted
    day, month = spending(rows, dt.date(2026, 12, 19))
    assert day.calls == 2 and month.calls == 3 and round(month.cost, 3) == 0.176
    assert day.line() == "$0.175 · 4.04 M tokens · 2 calls (screen 3.33 M, talk 709 k)"


def test_token_counts_read_easily():
    assert (tokens(950), tokens(12_400), tokens(4_235_137)) == ("950", "12 k", "4.24 M")


def test_each_request_counts_its_own_calls(tmp_path, caplog):
    client = LLMClient({"providers": {}, "routes": {"fast": "x"}}, tmp_path / "usage.jsonl")
    req = Request("draw a lighthouse")
    token = CURRENT.set(req)
    try:
        client._log_usage("control", "m", N(prompt_tokens=7000, completion_tokens=100), 0.0004, 1.0)
        client._log_usage("fast", "m", N(prompt_tokens=700, completion_tokens=50), 0.0001, 1.0)
    finally:
        CURRENT.reset(token)
    client._log_usage("fast", "m", N(prompt_tokens=1, completion_tokens=1), 0.0, 1.0)       # another request's
    assert (req.calls, req.tokens, round(req.cost, 4)) == (2, 7850, 0.0005)
    with caplog.at_level(logging.INFO, logger="owen.spend"):
        log_spend(req)
    assert "request cost: 2 AI calls, 7850 tokens, $0.0005" in caplog.text and "draw a lighthouse" in caplog.text
