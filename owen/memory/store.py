"""SQLite store. Phase 1: short-term conversation memory (recent turns)."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path


class MemoryStore:
    def __init__(self, path: Path | str) -> None:
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS turns ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " ts REAL NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL)"
            )
            self._conn.commit()

    def add_turn(self, role: str, content: str, ts: float | None = None) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO turns (ts, role, content) VALUES (?, ?, ?)",
                (ts if ts is not None else time.time(), role, content),
            )
            self._conn.commit()

    def recent_turns(self, limit: int = 20, max_age_hours: float | None = None) -> list[dict]:
        """Oldest-first list of {"role", "content"} for the LLM."""
        since = time.time() - max_age_hours * 3600 if max_age_hours else 0
        with self._lock:
            rows = self._conn.execute(
                "SELECT role, content FROM turns WHERE ts >= ? ORDER BY id DESC LIMIT ?",
                (since, limit),
            ).fetchall()
        turns = [{"role": r, "content": c} for r, c in reversed(rows)]
        # Never start the history with an assistant reply.
        while turns and turns[0]["role"] != "user":
            turns.pop(0)
        return turns

    def clear(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM turns")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
