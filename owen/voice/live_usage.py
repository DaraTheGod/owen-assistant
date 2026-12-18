"""How much of the live-hearing credit is used, per key - kept by Owen, because AssemblyAI shows the balance only on its
dashboard (no API for it). Every session reports the seconds it was billed; a new key starts a new count, so after
making a new account and pasting its key the control center shows the new free credit.

The key itself is never stored here: only the first 12 characters of its SHA-256."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any

PRICE_PER_HOUR = 0.45      # USD, assemblyai-stt-3-7-realtime-agent (AssemblyAI's streaming page, 2026-12-18)
FREE_CREDIT = 50.0         # USD a new AssemblyAI account gets
DASHBOARD = "https://www.assemblyai.com/dashboard"
RETRY_AFTER = 3600         # a key that was refused is tried again after this many seconds
_lock = threading.Lock()


def key_id(key: str) -> str:
    return hashlib.sha256(key.strip().encode()).hexdigest()[:12]


class LiveUsage:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _load(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _change(self, key: str, fn) -> None:  # noqa: ANN001
        with _lock:
            data = self._load()
            entry = data.setdefault(key_id(key), {"seconds": 0.0, "sessions": 0,
                                                  "since": dt.date.today().isoformat()})
            fn(entry)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            tmp.replace(self.path)

    def add(self, key: str, seconds: float) -> None:
        def add(e: dict) -> None:
            e["seconds"] = round(e.get("seconds", 0.0) + max(0.0, seconds), 1)
            e["sessions"] = e.get("sessions", 0) + 1
        self._change(key, add)

    def problem(self, key: str, text: str) -> None:
        """What the service said is wrong with the key ('' = it works again)."""
        def mark(e: dict) -> None:
            if text:
                e["problem"], e["problem_at"] = text, time.time()
            else:
                e.pop("problem", None)
                e.pop("problem_at", None)
        if text or self.report(key).get("problem"):
            self._change(key, mark)

    def refused_lately(self, key: str) -> bool:
        e = self._load().get(key_id(key), {})
        return bool(e.get("problem")) and time.time() - e.get("problem_at", 0) < RETRY_AFTER

    def report(self, key: str, price: float = PRICE_PER_HOUR, credit: float = FREE_CREDIT) -> dict[str, Any]:
        e = self._load().get(key_id(key), {})
        seconds = float(e.get("seconds", 0.0))
        used = seconds / 3600 * price
        left = max(0.0, credit - used)
        return {"seconds": seconds, "sessions": e.get("sessions", 0), "since": e.get("since", ""),
                "used_usd": used, "left_usd": left, "hours_left": left / price if price else 0.0,
                "problem": e.get("problem", "")}


def describe(r: dict[str, Any], credit: float = FREE_CREDIT) -> str:
    """One line for the control center."""
    if r.get("problem"):
        return (f"⚠ {r['problem']}. Make a new AssemblyAI account (or add credit), then paste the key above. "
                "Until then Owen uses the cloud ears.")
    talk = r["seconds"] / 60
    since = f" since {r['since']}" if r.get("since") else ""
    return (f"This key{since}: {talk:.0f} min heard, about ${r['used_usd']:.2f} used of ${credit:.0f} "
            f"→ about ${r['left_usd']:.2f} left (~{r['hours_left']:.0f} h of talking). "
            "Owen's own estimate; the exact balance is on the AssemblyAI dashboard.")


def classify(status: int | None = None, text: str = "") -> str:
    """Turn a refusal into words for the user ('' = not a key or credit problem)."""
    t = (text or "").lower()
    if status == 402 or any(w in t for w in ("balance", "credit", "insufficient", "payment", "funds")):
        return "AssemblyAI says this key is out of credit"
    if status in (401, 403) or any(w in t for w in ("auth", "invalid api key", "unauthorized", "forbidden")):
        return "AssemblyAI didn't accept this key"
    return ""
