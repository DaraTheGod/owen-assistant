"""Proactive alerts (PLAN §14d): Owen speaks up without being asked.

Triggers (each on/off under `proactive:` in config.yaml):
- battery at or below `low_percent` and not charging; plugged in at 100% for `full_minutes`;
- a download finished (new file in Downloads whose size stopped changing);
- a calendar event starting in `calendar_minutes`;
- a Telegram / Gmail notification from a VIP (names in `proactive.vip`): sender + a short preview,
  read from the Windows notification database (read-only, nothing logged, never sent to the LLM);
- the morning briefing, once a day, the first time Owen is running in the morning.
Background jobs and due reminders are announced by their own watchers (core/tasks.py, todo.py).

Polls every `interval_seconds` (at least 30). No LLM calls. Alerts go out as the "alert" event;
the app shows a toast and speaks only when no quiet mode (focus / gaming) is on.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import os
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

from owen.skills import modes

log = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "enabled": True, "interval_seconds": 30,
    "battery_low": True, "low_percent": 15, "battery_full": True, "full_minutes": 30,
    "downloads": True, "downloads_dir": "",
    "calendar": True, "calendar_minutes": 10,
    "vip_messages": True, "vip": [],
    "morning_briefing": True, "morning_hours": [5, 11],
}
PARTIAL = (".crdownload", ".part", ".tmp", ".partial", ".download", ".opdownload")
NOTIFY_DB = Path(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Notifications\wpndatabase.db"))


def settings(cfg: dict) -> dict:
    out = dict(DEFAULTS)
    out.update((cfg or {}).get("proactive") or {})
    return out


# ---------------------------------------------------------------- battery
class Battery:
    def __init__(self) -> None:
        self.low_said = False
        self.full_since: dt.datetime | None = None
        self.full_said = False

    def check(self, percent: float | None, plugged: bool | None, now: dt.datetime, s: dict) -> list[str]:
        if percent is None:
            return []
        out = []
        if plugged:
            self.low_said = False
        elif s["battery_low"] and percent <= s["low_percent"] and not self.low_said:
            self.low_said = True
            out.append(f"Battery is at {int(percent)} percent. You may want to plug in.")
        if plugged and percent >= 100:
            self.full_since = self.full_since or now
            if (s["battery_full"] and not self.full_said
                    and now - self.full_since >= dt.timedelta(minutes=s["full_minutes"])):
                self.full_said = True
                out.append("The battery has been full for a while. You can unplug the charger.")
        else:
            self.full_since, self.full_said = None, False
        return out


def read_battery() -> tuple[float | None, bool | None]:
    try:
        import psutil
        b = psutil.sensors_battery()
    except Exception:  # noqa: BLE001
        return None, None
    return (b.percent, b.power_plugged) if b else (None, None)


# ---------------------------------------------------------------- downloads
class Downloads:
    """A new file counts as finished once it is not a partial file and its size held still for one poll."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.known: set[str] | None = None
        self.pending: dict[str, int] = {}

    def _scan(self) -> dict[str, int]:
        found = {}
        try:
            for e in os.scandir(self.folder):
                if e.is_file() and not e.name.lower().endswith(PARTIAL) and not e.name.startswith("~$"):
                    found[e.name] = e.stat().st_size
        except OSError:
            pass
        return found

    def check(self) -> list[str]:
        now = self._scan()
        if self.known is None:          # first look: everything already there is old
            self.known = set(now)
            return []
        out = []
        for name, size in now.items():
            if name in self.known:
                continue
            if self.pending.get(name) == size and size > 0:
                self.known.add(name)
                self.pending.pop(name, None)
                out.append(f"Download finished: {Path(name).stem}.")
            else:
                self.pending[name] = size
        for name in list(self.pending):
            if name not in now:
                self.pending.pop(name)
        return out


# ---------------------------------------------------------------- calendar
class Calendar:
    def __init__(self, fetch: Callable[[], str | None]) -> None:
        self.fetch = fetch               # returns the ICS text, or None when no calendar is set up
        self.ics: str | None = None
        self.fetched: dt.datetime | None = None
        self.said: set[tuple[str, str]] = set()

    def check(self, now: dt.datetime, s: dict) -> list[str]:
        from owen.skills import calendar as cal
        if self.fetched is None or now - self.fetched >= dt.timedelta(minutes=10):
            self.fetched = now
            try:
                self.ics = self.fetch()
            except Exception:  # noqa: BLE001 - offline: try again later
                log.info("calendar fetch failed")
        if not self.ics:
            return []
        lead = dt.timedelta(minutes=s["calendar_minutes"])
        out = []
        for ev in cal.parse_events(self.ics):
            if ev.get("all_day") or not cal._occurs_on(ev, now.date()):
                continue
            start = dt.datetime.combine(now.date(), ev["start"].time())
            key = (start.isoformat(), ev.get("summary", ""))
            if now < start <= now + lead and key not in self.said:
                self.said.add(key)
                mins = max(1, round((start - now).total_seconds() / 60))
                out.append(f"Heads up: {ev.get('summary', 'an event')} starts in {mins} minutes.")
        return out


# ---------------------------------------------------------------- VIP notifications
def toast_texts(payload: bytes | str) -> list[str]:
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return []
    return [t.text.strip() for t in root.iter("text") if t.text and t.text.strip()]


def app_name(primary_id: str, texts: list[str]) -> str | None:
    pid = primary_id.lower()
    if "telegram" in pid:
        return "Telegram"
    if "gmail" in pid or any("mail.google.com" in t.lower() or "gmail" in t.lower() for t in texts):
        return "Gmail"
    return None


def preview(text: str, words: int = 10) -> str:
    w = text.split()
    return " ".join(w[:words]) + ("..." if len(w) > words else "")


class VipMessages:
    def __init__(self, db: Path = NOTIFY_DB) -> None:
        self.db = db
        self.last_id: int | None = None

    def _rows(self) -> list[tuple[int, str, bytes]]:
        if not self.db.exists():
            return []
        con = sqlite3.connect(f"file:{self.db.as_posix()}?mode=ro", uri=True, timeout=2)
        try:
            return con.execute(
                "SELECT n.Id, h.PrimaryId, n.Payload FROM Notification n "
                "JOIN NotificationHandler h ON h.RecordId = n.HandlerId "
                "WHERE n.Type = 'toast' AND n.Id > ? ORDER BY n.Id",
                (self.last_id or 0,)).fetchall()
        finally:
            con.close()

    def check(self, vips: list[str]) -> list[str]:
        try:
            rows = self._rows()
        except sqlite3.Error:
            return []
        if self.last_id is None:        # first look: old notifications are not news
            self.last_id = max((r[0] for r in rows), default=0)
            return []
        out = []
        names = [v.lower() for v in vips if v and v.strip()]
        for nid, pid, payload in rows:
            self.last_id = max(self.last_id, nid)
            texts = toast_texts(payload)
            app = app_name(pid or "", texts)
            if not app or not texts or not names:
                continue
            sender = texts[0]
            if not any(n in sender.lower() for n in names):
                continue
            body = preview(texts[1]) if len(texts) > 1 else ""
            out.append(f"{app} message from {sender}" + (f": {body}" if body else "."))
        return out


# ---------------------------------------------------------------- morning briefing
class Morning:
    def __init__(self, state_file: Path) -> None:
        self.file = state_file

    def _last(self) -> str:
        try:
            return json.loads(self.file.read_text("utf-8")).get("briefing", "")
        except (OSError, ValueError):
            return ""

    def due(self, now: dt.datetime, s: dict) -> bool:
        lo, hi = (list(s["morning_hours"]) + [5, 11])[:2]
        return bool(s["morning_briefing"]) and lo <= now.hour <= hi and self._last() != now.date().isoformat()

    def done(self, now: dt.datetime) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({"briefing": now.date().isoformat()}), "utf-8")


# ---------------------------------------------------------------- the loop
class Proactive:
    def __init__(self, context: dict, *, data_dir: Path, battery=read_battery,
                 ics: Callable[[], str | None] | None = None, notify_db: Path = NOTIFY_DB) -> None:
        self.context = context
        self.read_battery = battery
        self.battery = Battery()
        s = settings(context.get("cfg") or {})
        folder = Path(s["downloads_dir"]).expanduser() if s["downloads_dir"] else Path.home() / "Downloads"
        self.downloads = Downloads(folder)
        self.calendar = Calendar(ics or self._fetch_ics)
        self.vip = VipMessages(notify_db)
        self.morning = Morning(data_dir / "proactive.json")
        self.extra_vips: Callable[[], list[str]] = list   # VIPs added by voice (set in setup)

    def _fetch_ics(self) -> str | None:
        from owen.skills import web
        url = ((self.context.get("cfg") or {}).get("skills", {}).get("calendar_ics") or "").strip()
        if not url or url.startswith("${"):
            return None
        return web.http_get(url, timeout=12)

    def _checks(self, now: dt.datetime, s: dict) -> list[str]:
        """Blocking part (files, sqlite, network): runs in a worker thread."""
        out: list[str] = []
        for name, fn in (
            ("battery", lambda: self.battery.check(*self.read_battery(), now, s)),
            ("downloads", lambda: self.downloads.check() if s["downloads"] else []),
            ("calendar", lambda: self.calendar.check(now, s) if s["calendar"] else []),
            ("vip", lambda: self.vip.check(list(s["vip"] or []) + self.extra_vips())
             if s["vip_messages"] else []),
        ):
            try:
                out += fn()
            except Exception:  # noqa: BLE001 - one broken check must not stop the others
                log.exception("proactive check %s", name)
        return out

    async def tick(self, now: dt.datetime | None = None) -> list[str]:
        """One round of checks. Publishes each alert; returns them (for tests and logs)."""
        now = now or dt.datetime.now()
        s = settings(self.context.get("cfg") or {})
        if not s["enabled"]:
            return []
        alerts = await asyncio.to_thread(self._checks, now, s)
        if not modes.STATE.quiet and self.morning.due(now, s):
            from owen.skills.briefing import build_briefing
            try:
                alerts.append(await build_briefing(self.context, now))
                self.morning.done(now)
            except Exception:  # noqa: BLE001
                log.exception("morning briefing")
        events = self.context.get("events")
        for text in alerts:
            log.info("proactive alert (%d chars)", len(text))
            if events is not None:
                await events.publish("alert", text=text)
        return alerts

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001 - keep watching
                log.exception("proactive tick")
            every = settings(self.context.get("cfg") or {})["interval_seconds"]
            await asyncio.sleep(max(30.0, float(every or 30)))


class VipList:
    """VIP names added by voice (data/vip.json), on top of `proactive.vip` in config.yaml."""

    def __init__(self, file: Path) -> None:
        self.file = file

    def names(self) -> list[str]:
        try:
            return [str(n) for n in json.loads(self.file.read_text("utf-8"))]
        except (OSError, ValueError, TypeError):
            return []

    def set(self, name: str, add: bool) -> bool:
        cur = self.names()
        low = [n.lower() for n in cur]
        if add == (name.lower() in low):
            return False
        cur = cur + [name] if add else [n for n in cur if n.lower() != name.lower()]
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(cur), "utf-8")
        return True


def setup(context: dict) -> list:
    from owen.core.config import DATA
    from owen.core.safety import Safety
    from owen.skills.base import tool
    data_dir = Path(context.get("data_dir") or DATA)
    p = Proactive(context, data_dir=data_dir)
    vips = VipList(data_dir / "vip.json")
    p.extra_vips = vips.names
    context["proactive"] = p
    bg = context.get("background")
    if isinstance(bg, list):
        bg.append(p.run)

    def all_vips() -> list[str]:
        return list(settings(context.get("cfg") or {})["vip"] or []) + vips.names()

    @tool("set_vip", "Add or remove a VIP contact: Owen announces their Telegram/Gmail messages.",
          {"type": "object", "properties": {"name": {"type": "string"}, "add": {"type": "boolean"}},
           "required": ["name"]}, safety=Safety.NOTIFY)
    def set_vip(name: str, add: bool = True) -> str:
        name = name.strip()
        if not name:
            return "Whose messages should I watch for?"
        changed = vips.set(name, add)
        if add:
            return f"I'll tell you when {name} messages you." if changed else f"{name} is already a VIP."
        return f"Removed {name} from your VIPs." if changed else f"{name} wasn't on the list."

    @tool("list_vips", "List VIP contacts whose messages Owen announces.")
    def list_vips() -> str:
        names = all_vips()
        return "Your VIPs: " + ", ".join(names) + "." if names else "You have no VIPs yet."

    return [set_vip, list_vips]
