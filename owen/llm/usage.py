"""What the AI calls cost: today, this month, and by kind of work (from data/usage.jsonl)."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

# Route names in plain words for the owner.
KIND = {"fast": "talk", "control": "screen", "task": "tasks", "vision": "looking", "ears": "hearing",
        "smart": "designs", "check": "checks"}


@dataclass
class Spend:
    calls: int = 0
    tokens: int = 0
    cost: float = 0.0
    by_kind: dict[str, int] = field(default_factory=dict)      # tokens per kind of work

    def add(self, row: dict) -> None:
        t = int(row.get("prompt_tokens") or 0) + int(row.get("completion_tokens") or 0)
        self.calls += 1
        self.tokens += t
        self.cost += float(row.get("cost_usd") or 0.0)
        kind = KIND.get(str(row.get("route")), str(row.get("route") or "other"))
        self.by_kind[kind] = self.by_kind.get(kind, 0) + t

    def line(self) -> str:
        """'$0.182 · 4.24 M tokens · 545 calls (screen 3.33 M, talk 0.71 M, ...)'"""
        kinds = sorted(self.by_kind.items(), key=lambda kv: -kv[1])[:4]
        parts = ", ".join(f"{k} {tokens(v)}" for k, v in kinds if v)
        return f"${self.cost:.3f} · {tokens(self.tokens)} tokens · {self.calls} calls" + (f" ({parts})" if parts else "")


def tokens(n: int) -> str:
    return f"{n / 1e6:.2f} M" if n >= 1e6 else f"{n / 1e3:.0f} k" if n >= 1e3 else str(n)


def spending(rows: list[dict], today: dt.date | None = None) -> tuple[Spend, Spend]:
    """(today, this month)."""
    today = today or dt.date.today()
    day, month = today.isoformat(), today.strftime("%Y-%m")
    d, m = Spend(), Spend()
    for r in rows:
        if r.get("month") == month:
            m.add(r)
            if str(r.get("ts", "")).startswith(day):
                d.add(r)
    return d, m
