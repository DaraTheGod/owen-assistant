"""Other sound goes down while Owen talks and comes back afterwards, like a car radio during directions.

Only apps that are playing right now are lowered, to `level` of their own volume in Windows' per-app mixer; Owen's own
voice is never touched. Everything runs on one thread of its own, because Windows' audio objects belong to the thread
that made them. If Owen stops while the sound is down, its next start puts the sound back (data/ducked.json)."""
from __future__ import annotations

import json
import logging
import os
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)
ACTIVE = 1                       # AudioSessionStateActive: the app is making sound now
CLOSE = 0.02                     # volumes this close count as "not changed by the user"


def _com() -> None:
    try:
        import comtypes
        comtypes.CoInitialize()
    except Exception:  # noqa: BLE001 - not on Windows: nothing to lower
        pass


def _sessions() -> list[Any]:
    from pycaw.pycaw import AudioUtilities
    return list(AudioUtilities.GetAllSessions())


class Duck:
    def __init__(self, level: float = 0.2, store: Path | None = None,
                 sessions: Callable[[], list[Any]] = _sessions, own_pid: int | None = None) -> None:
        self.level, self.store, self._sessions = level, store, sessions
        self.own_pid = os.getpid() if own_pid is None else own_pid
        self.saved: dict[str, float] = {}            # session -> its volume before Owen lowered it
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="owen-duck", initializer=_com)

    def down(self) -> Future:
        """Lower what is playing now (returns at once; the future says how many apps went down)."""
        return self._pool.submit(self._safe, self._down)

    def up(self) -> Future:
        """Put back what Owen lowered, unless the user changed that app's volume meanwhile."""
        return self._pool.submit(self._safe, self._up)

    def recover(self) -> Future:
        """At start: sound left low by an Owen that stopped while talking goes back up."""
        def job() -> int:
            if self.store and self.store.exists():
                try:
                    self.saved = {str(k): float(v) for k, v in json.loads(self.store.read_text("utf-8")).items()}
                except (OSError, ValueError):
                    self.saved = {}
            return self._up()
        return self._pool.submit(self._safe, job)

    @staticmethod
    def _safe(job: Callable[[], int]) -> int:
        try:
            return job()
        except Exception as e:  # noqa: BLE001 - sound is a nicety: never break speaking over it
            log.info("couldn't change other apps' volume: %s", type(e).__name__)
            return 0

    def _down(self) -> int:
        for s in self._sessions():
            if s.ProcessId in (0, self.own_pid) or s.State != ACTIVE:
                continue
            key = s.InstanceIdentifier
            if key in self.saved:
                continue
            vol = s.SimpleAudioVolume
            before = float(vol.GetMasterVolume())
            if before <= CLOSE:
                continue
            self.saved[key] = before
            vol.SetMasterVolume(before * self.level, None)
        self._write()
        return len(self.saved)

    def _up(self) -> int:
        if not self.saved:
            return 0
        back = 0
        for s in self._sessions():
            before = self.saved.get(s.InstanceIdentifier)
            if before is None:
                continue
            vol = s.SimpleAudioVolume
            if abs(float(vol.GetMasterVolume()) - before * self.level) <= CLOSE:
                vol.SetMasterVolume(before, None)
                back += 1
        self.saved = {}
        self._write()
        return back

    def _write(self) -> None:
        if not self.store:
            return
        try:
            if self.saved:
                self.store.write_text(json.dumps(self.saved), "utf-8")
            else:
                self.store.unlink(missing_ok=True)
        except OSError:
            pass
