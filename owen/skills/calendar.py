"""Calendar: today's events from a private ICS link (config skills.calendar_ics), and adding an event
through Google Calendar's own "new event" page (Owen fills it in; you press Save)."""
from __future__ import annotations

import asyncio
import datetime as dt
import re
import urllib.parse
from typing import Any

from owen.core.safety import Safety
from owen.skills import web
from owen.skills.base import Tool, tool


def _unfold(ics: str) -> list[str]:
    """ICS lines continue on the next line when it starts with a space or tab."""
    out: list[str] = []
    for line in ics.replace("\r\n", "\n").split("\n"):
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
        else:
            out.append(line)
    return out


def _parse_dt(value: str, params: str) -> tuple[dt.datetime, bool]:
    """(local naive datetime, all_day) from a DTSTART value."""
    v = value.strip()
    if "VALUE=DATE" in params or re.fullmatch(r"\d{8}", v):
        return dt.datetime.strptime(v[:8], "%Y%m%d"), True
    if v.endswith("Z"):
        utc = dt.datetime.strptime(v[:15], "%Y%m%dT%H%M%S").replace(tzinfo=dt.timezone.utc)
        return utc.astimezone().replace(tzinfo=None), False
    return dt.datetime.strptime(v[:15], "%Y%m%dT%H%M%S"), False  # floating or TZID: treat as local


def parse_events(ics: str) -> list[dict]:
    events: list[dict] = []
    cur: dict | None = None
    for line in _unfold(ics):
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT":
            if cur and "start" in cur:
                events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            key, value = line.split(":", 1)
            name, _, params = key.partition(";")
            if name == "DTSTART":
                try:
                    cur["start"], cur["all_day"] = _parse_dt(value, params)
                except ValueError:
                    pass
            elif name == "SUMMARY":
                cur["summary"] = value.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").strip()
            elif name == "RRULE":
                cur["rrule"] = value
    return events


def _occurs_on(ev: dict, day: dt.date) -> bool:
    start: dt.date = ev["start"].date()
    if start == day:
        return True
    rule = ev.get("rrule", "")
    if not rule or start > day:
        return False
    m = re.search(r"UNTIL=(\d{8})", rule)
    if m and dt.datetime.strptime(m.group(1), "%Y%m%d").date() < day:
        return False
    if "FREQ=DAILY" in rule:
        return True
    if "FREQ=WEEKLY" in rule:
        days = re.search(r"BYDAY=([A-Z,]+)", rule)
        names = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
        wanted = days.group(1).split(",") if days else [names[start.weekday()]]
        return names[day.weekday()] in wanted
    if "FREQ=MONTHLY" in rule:
        return start.day == day.day
    if "FREQ=YEARLY" in rule:
        return (start.month, start.day) == (day.month, day.day)
    return False


def events_on(ics: str, day: dt.date) -> list[tuple[str, str]]:
    """[(time, summary)] for a day, sorted; time is '' for all-day events."""
    found = []
    for ev in parse_events(ics):
        if _occurs_on(ev, day):
            t = "" if ev.get("all_day") else ev["start"].strftime("%I:%M %p").lstrip("0")
            found.append((ev["start"].time() if not ev.get("all_day") else dt.time(0), t,
                          ev.get("summary", "an event")))
    found.sort(key=lambda x: x[0])
    return [(t, s) for _, t, s in found]


def say_events(events: list[tuple[str, str]]) -> str:
    if not events:
        return "Nothing on your calendar today."
    items = [f"{s} at {t}" if t else f"{s}, all day" for t, s in events[:6]]
    more = f", and {len(events) - 6} more" if len(events) > 6 else ""
    return "On your calendar: " + "; ".join(items) + more + "."


def today_events(cfg: dict, now: dt.datetime | None = None) -> list[tuple[str, str]] | None:
    """None when no calendar link is configured."""
    url = ((cfg.get("skills") or {}).get("calendar_ics") or "").strip()
    if not url or url.startswith("${"):
        return None
    return events_on(web.http_get(url, timeout=12), (now or dt.datetime.now()).date())


def add_event_url(title: str, start: dt.datetime, minutes: int = 60) -> str:
    end = start + dt.timedelta(minutes=minutes)
    fmt = "%Y%m%dT%H%M%S"
    q = urllib.parse.urlencode({"action": "TEMPLATE", "text": title,
                                "dates": f"{start.strftime(fmt)}/{end.strftime(fmt)}"})
    return "https://calendar.google.com/calendar/render?" + q


def setup(context: dict) -> list[Tool]:
    cfg: dict[str, Any] = context.get("cfg") or {}

    async def todays_events() -> str:
        try:
            events = await asyncio.to_thread(today_events, cfg)
        except Exception as e:  # noqa: BLE001
            return f"I couldn't reach your calendar: {e}."
        if events is None:
            return ("Your calendar isn't connected. In Google Calendar settings, copy the 'secret address in "
                    "iCal format' and put it in config.yaml under skills: calendar_ics.")
        return say_events(events)

    async def add_event(title: str, when: str, minutes: int = 60) -> str:
        from owen.skills.todo import parse_when
        start = parse_when(when)
        if start is None:
            return f"I didn't understand the time '{when}'. Try 'tomorrow at 3 pm'."
        await asyncio.to_thread(web.open_in_chrome, add_event_url(title, start, int(minutes or 60)))
        return f"I opened a new event, {title}, {start:%A at %I:%M %p}. Check it and press Save."

    def _describe(a: dict) -> str:
        return f"add '{a.get('title', '')}' to your calendar {a.get('when', '')}"

    return [
        tool("todays_events", "Read today's calendar events.")(todays_events),
        tool("add_event", "Add an event to Google Calendar (opens it filled in for the user to save).",
             {"type": "object", "properties": {
                 "title": {"type": "string"},
                 "when": {"type": "string", "description": "e.g. 'tomorrow at 3pm'"},
                 "minutes": {"type": "integer", "description": "length, default 60"}},
              "required": ["title", "when"]},
             safety=Safety.CONFIRM, describe=_describe)(add_event),
    ]
