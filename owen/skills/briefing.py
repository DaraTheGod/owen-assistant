"""Morning briefing: greeting, weather, to-dos and reminders due today, and three headlines.

Every part runs at the same time with its own time limit, so one slow source never holds
the briefing up; the whole thing is capped well under 30 seconds.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import xml.etree.ElementTree as ET

from owen.skills import calendar as cal
from owen.skills import web
from owen.skills.base import Tool, tool

log = logging.getLogger(__name__)

FEEDS = ["https://feeds.bbci.co.uk/news/world/rss.xml",
         "https://feeds.reuters.com/reuters/topNews"]
PART_TIMEOUT = 12.0


def greeting(now: dt.datetime, address: str = "") -> str:
    part = "morning" if now.hour < 12 else "afternoon" if now.hour < 18 else "evening"
    who = f", {address}" if address else ""
    return f"Good {part}{who}. It's {now.strftime('%A, %B')} {now.day}, {now.strftime('%I:%M %p').lstrip('0')}."


def parse_headlines(xml_text: str, n: int = 3) -> list[str]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    titles = [(i.findtext("title") or "").strip() for i in root.iter("item")]
    return [t for t in titles if t][:n]


def headlines(n: int = 3) -> list[str]:
    for url in FEEDS:
        try:
            found = parse_headlines(web.http_get(url, timeout=8), n)
        except Exception:
            log.info("feed failed: %s", url)
            continue
        if found:
            return found
    return []


def say_list(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


async def _part(fn, *args, default=None):
    try:
        return await asyncio.wait_for(asyncio.to_thread(fn, *args), PART_TIMEOUT)
    except Exception:
        log.info("briefing part failed: %s", getattr(fn, "__name__", fn))
        return default


async def build_briefing(context: dict, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now()
    cfg = context.get("cfg") or {}
    skills = cfg.get("skills", {}) or {}
    address = (cfg.get("assistant", {}) or {}).get("user_title", "") or ""
    store = context.get("todo_store")

    def weather() -> str:
        return web.weather("", skills.get("weather_city", ""), skills.get("units", "metric"))

    def due() -> tuple[list[str], list[str]]:
        return store.due_today(now) if store else ([], [])

    def events():
        return cal.today_events(cfg, now)

    wx, (todos, rems), news, evs = await asyncio.gather(
        _part(weather, default=""), _part(due, default=([], [])), _part(headlines, default=[]),
        _part(events, default=None))

    parts = [greeting(now, address)]
    if wx and not wx.startswith("I couldn't"):
        parts.append(wx)
    if evs is not None:
        parts.append(cal.say_events(evs))
    if rems:
        parts.append(f"Reminders today: {say_list(rems)}.")
    if todos:
        shown = todos[:5]
        more = f", plus {len(todos) - 5} more" if len(todos) > 5 else ""
        parts.append(f"On your list: {say_list(shown)}{more}.")
    elif not rems:
        parts.append("Nothing on your list today.")
    if news:
        parts.append("Headlines: " + " ... ".join(news) + ".")
    return " ".join(parts)


def setup(context: dict) -> list[Tool]:
    async def briefing() -> str:
        return await build_briefing(context)

    return [tool("briefing", "Give the daily briefing: greeting, weather, calendar events, reminders and to-dos due today, "
                 "and three news headlines. Use for 'good morning', 'brief me', 'what's my day'.")(briefing)]
