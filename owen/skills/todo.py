"""Phase 7 to-dos and reminders, kept in SQLite so they survive a restart.

A background watcher fires due reminders through the "reminder" event (spoken + toast), including
any that came due while Owen was off.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
import sqlite3
import threading
from pathlib import Path
from typing import Any

from owen.core.safety import Safety
from owen.skills.base import Tool, tool

log = logging.getLogger(__name__)

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
UNITS = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
         "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
         "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
         "d": 86400, "day": 86400, "days": 86400, "week": 604800, "weeks": 604800}
PARTS = {"morning": 8, "noon": 12, "midday": 12, "afternoon": 15, "evening": 18, "tonight": 20, "night": 20}
WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10,
         "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "few": 3, "couple": 2}

CLOCK = r"(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?"


def _hour(h: int, minute: int, ampm: str | None, day: dt.date, now: dt.datetime) -> dt.datetime:
    ampm = (ampm or "").replace(".", "").lower()
    if ampm == "pm" and h < 12:
        h += 12
    elif ampm == "am" and h == 12:
        h = 0
    when = dt.datetime.combine(day, dt.time(h % 24, minute))
    if not ampm and 1 <= h <= 11:
        # No am/pm: "at 8" means the next 8 o'clock that is still ahead; early hours (1-6) mean pm.
        if h <= 6:
            when += dt.timedelta(hours=12)
        elif when <= now and day == now.date():
            when += dt.timedelta(hours=12)
    return when


def parse_when(text: str, now: dt.datetime | None = None) -> dt.datetime | None:
    """Turn 'in 10 minutes', 'tomorrow at 8', 'at 5pm', 'friday at 9am', '2026-12-18 08:00' into a time."""
    now = now or dt.datetime.now()
    s = text.lower().strip()
    s = re.sub(r"half an hour", "30 minutes", s)
    s = re.sub(r"\bo'?clock\b", "", s)

    try:
        return dt.datetime.fromisoformat(s.replace("t", " ", 1) if re.match(r"\d{4}-\d\d-\d\dt", s) else s)
    except ValueError:
        pass

    m = re.search(r"\bin\s+(\d+|[a-z-]+)\s*(?:of\s+)?([a-z]+)", s)
    if m and m.group(2) in UNITS:
        n = int(m.group(1)) if m.group(1).isdigit() else WORDS.get(m.group(1))
        if n:
            return now + dt.timedelta(seconds=n * UNITS[m.group(2)])

    day: dt.date | None = None
    if "day after tomorrow" in s:
        day = now.date() + dt.timedelta(days=2)
    elif re.search(r"\btomorrow\b", s):
        day = now.date() + dt.timedelta(days=1)
    elif re.search(r"\btoday\b|\btonight\b", s):
        day = now.date()
    else:
        for i, w in enumerate(WEEKDAYS):
            if re.search(rf"\b{w}\b", s):
                ahead = (i - now.weekday()) % 7 or 7
                day = now.date() + dt.timedelta(days=ahead)
                break

    m = re.search(rf"\bat\s+{CLOCK}", s) or re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)(?![a-z])", s) \
        or (re.search(rf"\b{CLOCK}\s*$", s) if day else None) \
        or re.search(r"\b(\d{1,2}):(\d{2})\b()", s)
    if m:
        h, minute = int(m.group(1)), int(m.group(2) or 0)
        if h > 23 or minute > 59:
            return None
        when = _hour(h, minute, m.group(3), day or now.date(), now)
        if day is None and when <= now:
            when += dt.timedelta(days=1)
        return when

    for word, h in PARTS.items():
        if re.search(rf"\b{word}\b", s):
            when = dt.datetime.combine(day or now.date(), dt.time(h, 0))
            if when <= now:
                when += dt.timedelta(days=1)
            return when
    if day is not None:
        return dt.datetime.combine(day, dt.time(9, 0))
    return None


def split_reminder(sentence: str) -> tuple[str, str]:
    """'remind me tomorrow at 8 to call mom' -> ('call mom', 'tomorrow at 8')."""
    s = re.sub(r"^\s*(please\s+)?remind me\s*", "", sentence.strip(), flags=re.I).rstrip(".!? ")
    m = re.search(r"\b(?:to|that|about)\s+(.+)$", s, re.I)
    if not m:
        return s, s
    what, when = m.group(1), s[:m.start()].strip()
    if not when:  # "remind me to call mom tomorrow at 8"
        t = re.search(r"\s+(in\s+\d.*|in\s+(?:an?|half)\b.*|(?:tomorrow|today|tonight|on\s+\w+day|"
                      r"next\s+\w+|this\s+\w+|at\s+\d).*)$", what, re.I)
        if t:
            what, when = what[:t.start()], t.group(1)
    return what.strip(), when.strip()


def say_time(when: dt.datetime, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now()
    clock = when.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
    if when.date() == now.date():
        return f"today at {clock}"
    if when.date() == now.date() + dt.timedelta(days=1):
        return f"tomorrow at {clock}"
    if (when.date() - now.date()).days < 7:
        return f"{when.strftime('%A')} at {clock}"
    return f"{when.strftime('%B')} {when.day} at {clock}"


class TodoStore:
    def __init__(self, path: Path | str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(
                "CREATE TABLE IF NOT EXISTS todos(id INTEGER PRIMARY KEY, text TEXT NOT NULL, due TEXT,"
                " done INTEGER DEFAULT 0, created TEXT DEFAULT CURRENT_TIMESTAMP);"
                "CREATE TABLE IF NOT EXISTS reminders(id INTEGER PRIMARY KEY, text TEXT NOT NULL,"
                " due_ts REAL NOT NULL, fired INTEGER DEFAULT 0);")
            self._conn.commit()

    def _q(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            cur = self._conn.execute(sql, args)
            self._conn.commit()
            return cur.fetchall()

    # to-dos
    def add_todo(self, text: str, due: str = "") -> int:
        with self._lock:
            cur = self._conn.execute("INSERT INTO todos(text, due) VALUES(?, ?)", (text, due or None))
            self._conn.commit()
            return int(cur.lastrowid)

    def todos(self, include_done: bool = False) -> list[tuple[int, str, str | None]]:
        sql = "SELECT id, text, due FROM todos" + ("" if include_done else " WHERE done=0") + " ORDER BY id"
        return [(r[0], r[1], r[2]) for r in self._q(sql)]

    def complete(self, query: str) -> str | None:
        for tid, text, _ in self.todos():
            if query.strip().isdigit() and int(query) == tid or query.lower() in text.lower():
                self._q("UPDATE todos SET done=1 WHERE id=?", (tid,))
                return text
        return None

    # reminders
    def add_reminder(self, text: str, when: dt.datetime) -> int:
        with self._lock:
            cur = self._conn.execute("INSERT INTO reminders(text, due_ts) VALUES(?, ?)", (text, when.timestamp()))
            self._conn.commit()
            return int(cur.lastrowid)

    def reminders(self) -> list[tuple[int, str, dt.datetime]]:
        rows = self._q("SELECT id, text, due_ts FROM reminders WHERE fired=0 ORDER BY due_ts")
        return [(r[0], r[1], dt.datetime.fromtimestamp(r[2])) for r in rows]

    def cancel(self, query: str) -> str | None:
        for rid, text, _ in self.reminders():
            if query.strip().isdigit() and int(query) == rid or query.lower() in text.lower():
                self._q("DELETE FROM reminders WHERE id=?", (rid,))
                return text
        return None

    def due(self, now: dt.datetime | None = None) -> list[tuple[int, str, dt.datetime]]:
        now = now or dt.datetime.now()
        return [r for r in self.reminders() if r[2] <= now]

    def mark_fired(self, rid: int) -> None:
        self._q("UPDATE reminders SET fired=1 WHERE id=?", (rid,))

    def due_today(self, now: dt.datetime | None = None) -> tuple[list[str], list[str]]:
        """(open to-dos, reminders still due today) for the briefing."""
        now = now or dt.datetime.now()
        end = dt.datetime.combine(now.date(), dt.time(23, 59, 59))
        todos = [t for _, t, _ in self.todos()]
        rems = [f"{t} at {w.strftime('%I:%M %p').lstrip('0')}" for _, t, w in self.reminders() if w <= end]
        return todos, rems


async def fire_due(store: TodoStore, events: Any, now: dt.datetime | None = None) -> int:
    """Publish every due reminder once. Late ones (missed while Owen was off) say so."""
    now = now or dt.datetime.now()
    n = 0
    for rid, text, when in store.due(now):
        store.mark_fired(rid)
        late = (now - when).total_seconds() > 300
        label = f"{text} (this was due {say_time(when, now)})" if late else text
        if events is not None:
            await events.publish("reminder", label=label, timer_id=0)
        n += 1
    return n


def watcher(store: TodoStore, events: Any, every: float = 20.0):
    async def run() -> None:
        while True:
            try:
                await fire_due(store, events)
            except Exception:  # noqa: BLE001 - keep watching
                log.exception("reminder watcher")
            await asyncio.sleep(every)
    return run


def setup(context: dict) -> list[Tool]:
    data_dir = context.get("data_dir")
    if data_dir is None:
        from owen.core.config import DATA
        data_dir = DATA
    store = context.get("todo_store") or TodoStore(Path(data_dir) / "owen.todo.db")
    context["todo_store"] = store
    bg = context.get("background")
    if isinstance(bg, list):
        bg.append(watcher(store, context.get("events")))

    def add_todo(text: str, due: str = "") -> str:
        store.add_todo(text.strip(), due)
        return f"Added to your to-do list: {text.strip()}."

    def list_todos() -> str:
        items = store.todos()
        if not items:
            return "Your to-do list is empty."
        return f"{len(items)} on your list: " + "; ".join(
            f"{i}. {t}" + (f" (due {d})" if d else "") for i, (_, t, d) in enumerate(items, 1))

    def complete_todo(item: str) -> str:
        done = store.complete(item)
        return f"Done: {done}." if done else f"I couldn't find '{item}' on your list."

    def remind_me(text: str, when: str) -> str:
        at = parse_when(when)
        if at is None:
            return f"I couldn't tell when '{when}' is. Try 'in 20 minutes' or 'tomorrow at 8 am'."
        if at <= dt.datetime.now():
            return "That time has already passed."
        store.add_reminder(text.strip(), at)
        return f"I'll remind you {say_time(at)} to {text.strip()}."

    def list_reminders() -> str:
        items = store.reminders()
        if not items:
            return "No reminders set."
        return "Reminders: " + "; ".join(f"{t} {say_time(w)}" for _, t, w in items)

    def cancel_reminder(item: str) -> str:
        gone = store.cancel(item)
        return f"Cancelled the reminder to {gone}." if gone else f"No reminder matches '{item}'."

    return [
        tool("add_todo", "Add an item to the user's to-do list (saved across restarts).",
             {"text": {"type": "string"}, "due": {"type": "string"}})(add_todo),
        tool("list_todos", "Read the open to-do list.")(list_todos),
        tool("complete_todo", "Mark a to-do done, by its number or words from it.",
             {"item": {"type": "string"}})(complete_todo),
        tool("remind_me", "Set a reminder at a time, saved across restarts. when is natural language: "
             "'in 20 minutes', 'tomorrow at 8 am', 'friday at 5pm', 'tonight'. Use set_timer for short "
             "countdowns only.",
             {"text": {"type": "string"}, "when": {"type": "string"}})(remind_me),
        tool("list_reminders", "List upcoming reminders.")(list_reminders),
        tool("cancel_reminder", "Cancel a reminder by its words or number.",
             {"item": {"type": "string"}}, safety=Safety.NOTIFY,
             describe=lambda a: f"Cancelling the reminder about {a.get('item', '')}.")(cancel_reminder),
    ]
