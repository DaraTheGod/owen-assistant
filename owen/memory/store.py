"""SQLite store: conversation turns (short-term), facts and daily episodes (long-term).

Long-term rows carry an optional embedding (float32 blob). Search is cosine similarity with
numpy when embeddings exist, and falls back to keyword overlap when they don't (offline, no key,
or the embedding model changed size).
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Sequence

import numpy as np

Vector = Sequence[float]

STOPWORDS = frozenset(
    "a an the is are was were be been am i me my mine you your yours he she it its we our they "
    "their them his her of to in on at for with and or but not no do does did that this these "
    "those what which who whom when where how why about from as by so if then than too very can "
    "will just please owen tell know remember".split())

DUPLICATE_SCORE = 0.92   # cosine above this = the same fact, so update it instead of adding


def _norm(text: str) -> str:
    return re.sub(r"[^\w\s]", "", text.lower()).strip()


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", text.lower()) if w not in STOPWORDS and len(w) > 1}


def keyword_score(query: str, text: str) -> float:
    """Share of the query's content words found in text (0..1)."""
    q = _words(query)
    if not q:
        return 0.0
    t = _words(text)
    # count a hit for "sisters" vs "sister" too
    hits = sum(1 for w in q if w in t or any(x.startswith(w) or w.startswith(x) for x in t if len(x) > 3))
    return hits / len(q)


def _blob(vec: Vector | None) -> bytes | None:
    if vec is None or len(vec) == 0:
        return None
    return np.asarray(vec, dtype=np.float32).tobytes()


def _vec(blob: bytes | None) -> np.ndarray | None:
    return None if not blob else np.frombuffer(blob, dtype=np.float32)


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    if a.shape != b.shape:
        return -1.0
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    return 0.0 if na == 0 or nb == 0 else float(np.dot(a, b) / (na * nb))


class MemoryStore:
    def __init__(self, path: Path | str) -> None:
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(
                "CREATE TABLE IF NOT EXISTS turns ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " ts REAL NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL);"
                "CREATE TABLE IF NOT EXISTS facts ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL,"
                " created REAL NOT NULL, updated REAL NOT NULL, embedding BLOB);"
                "CREATE TABLE IF NOT EXISTS episodes ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, summary TEXT NOT NULL,"
                " created REAL NOT NULL, upto_turn INTEGER NOT NULL DEFAULT 0, embedding BLOB);"
            )
            self._conn.commit()

    # ------------------------------------------------------------------ turns (short-term)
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

    def last_turn_at(self) -> float | None:
        """When something was last said, or None."""
        with self._lock:
            row = self._conn.execute("SELECT MAX(ts) FROM turns").fetchone()
        return row[0] if row else None

    def turns_after(self, turn_id: int, limit: int = 200) -> list[dict]:
        """Turns with id > turn_id, oldest first, as {"id", "ts", "role", "content"}."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, ts, role, content FROM turns WHERE id > ? ORDER BY id LIMIT ?",
                (turn_id, limit),
            ).fetchall()
        return [{"id": i, "ts": ts, "role": r, "content": c} for i, ts, r, c in rows]

    def clear(self) -> None:
        """Clear the conversation (turns). Facts and episodes stay."""
        with self._lock:
            self._conn.execute("DELETE FROM turns")
            self._conn.commit()

    # ------------------------------------------------------------------ facts (long-term)
    def add_fact(self, text: str, embedding: Vector | None = None) -> tuple[int, str]:
        """Save a fact. Returns (id, "added" | "exists" | "updated").

        The same text again just touches it; a near-duplicate (by embedding) replaces the old
        wording, so "my sister is Sophea" then "my sister Sophea is 20" keeps one fact."""
        text = text.strip()
        now = time.time()
        vec = None if embedding is None or len(embedding) == 0 else np.asarray(embedding, np.float32)
        with self._lock:
            rows = self._conn.execute("SELECT id, text, embedding FROM facts").fetchall()
            for fid, old, blob in rows:
                if _norm(old) == _norm(text):
                    self._conn.execute("UPDATE facts SET updated=? WHERE id=?", (now, fid))
                    self._conn.commit()
                    return fid, "exists"
            if vec is not None:
                best = max(((fid, _cosine(vec, v)) for fid, _, b in rows
                            if (v := _vec(b)) is not None), key=lambda x: x[1], default=None)
                if best and best[1] >= DUPLICATE_SCORE:
                    self._conn.execute("UPDATE facts SET text=?, updated=?, embedding=? WHERE id=?",
                                       (text, now, _blob(vec), best[0]))
                    self._conn.commit()
                    return best[0], "updated"
            cur = self._conn.execute(
                "INSERT INTO facts (text, created, updated, embedding) VALUES (?, ?, ?, ?)",
                (text, now, now, _blob(vec)))
            self._conn.commit()
            return int(cur.lastrowid), "added"

    def list_facts(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, text, created, updated FROM facts ORDER BY id").fetchall()
        return [{"id": i, "text": t, "created": c, "updated": u} for i, t, c, u in rows]

    def delete_fact(self, fact_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM facts WHERE id=?", (fact_id,))
            self._conn.commit()
        return cur.rowcount > 0

    def clear_facts(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM facts")
            self._conn.commit()

    def search_facts(self, query: str, embedding: Vector | None = None, k: int = 4,
                     min_score: float = 0.3) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT id, text, embedding FROM facts").fetchall()
        return _rank(query, embedding, [(i, t, b) for i, t, b in rows], k, min_score)

    # ------------------------------------------------------------------ episodes (daily summaries)
    def add_episode(self, day: str, summary: str, upto_turn: int,
                    embedding: Vector | None = None) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO episodes (day, summary, created, upto_turn, embedding) VALUES (?, ?, ?, ?, ?)",
                (day, summary.strip(), time.time(), upto_turn, _blob(embedding)))
            self._conn.commit()
            return int(cur.lastrowid)

    def list_episodes(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, day, summary, upto_turn FROM episodes ORDER BY id").fetchall()
        return [{"id": i, "day": d, "summary": s, "upto_turn": u} for i, d, s, u in rows]

    def summarized_upto(self) -> int:
        """Last turn id already folded into an episode (0 = none)."""
        with self._lock:
            row = self._conn.execute("SELECT MAX(upto_turn) FROM episodes").fetchone()
        return int(row[0] or 0)

    def search_episodes(self, query: str, embedding: Vector | None = None, k: int = 2,
                        min_score: float = 0.3) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT id, day, summary, embedding FROM episodes").fetchall()
        return _rank(query, embedding, [(i, f"{d}: {s}", b) for i, d, s, b in rows], k, min_score)

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def _rank(query: str, embedding: Vector | None, rows: list[tuple[int, str, bytes | None]],
          k: int, min_score: float) -> list[dict]:
    """Best k rows by cosine (when both sides have a vector of the same size) else keyword overlap."""
    q = None if embedding is None or len(embedding) == 0 else np.asarray(embedding, np.float32)
    scored = []
    for rid, text, blob in rows:
        v = _vec(blob)
        if q is not None and v is not None and v.shape == q.shape:
            score = _cosine(q, v)
        else:
            score = keyword_score(query, text)
        if score >= min_score:
            scored.append({"id": rid, "text": text, "score": round(score, 3)})
    scored.sort(key=lambda r: r["score"], reverse=True)
    return scored[:k]
