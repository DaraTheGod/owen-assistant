"""The small fixed sentences, each in several wordings, so Owen doesn't sound like a machine.

`pick` never gives the same wording twice in a row. `hello` writes a new greeting for this moment."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import random
import re
import time
from collections import deque
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

POOLS: dict[str, tuple[str, ...]] = {
    "called": ("Yes?", "Mm-hm?", "I'm here.", "Go ahead.", "What's up?", "I'm listening.", "Hm?", "Tell me.", "Right here."),
    "confirm": ("Shall I go ahead?", "Should I do it?", "Okay to go ahead?", "Want me to do that?", "Do I go ahead?"),
    "yes_or_no": ("Sorry, was that a yes or a no?", "I didn't catch that. Yes or no?", "Say that again for me, yes or no?"),
    "no_answer": ("No answer, so I'll leave it.", "I didn't hear a yes, so I won't do it.", "I'll leave that alone for now."),
    "declined": ("Okay, I won't.", "Alright, I'll leave it.", "No problem, I haven't done anything.", "Fair enough, left as it was."),
    "done": ("Done.", "That's done.", "All set.", "There you go.", "Sorted."),
    "empty": ("Sorry, I lost my thread there. Ask me again?", "That one slipped away from me. Say it once more?",
              "Sorry, I didn't get an answer together. Ask me again?"),
    "working": ("On it. Go ahead if you need something else.", "Working on it, keep talking if you like.",
                "Give me a moment. You can ask me other things meanwhile.", "That'll take a bit. I'm listening in the meantime."),
    "back_to": ("Okay, back to your other question.", "Right, I've got the other thing now.", "Here's what you asked before.",
                "Alright, the other job is done."),
    "failed": ("That one went wrong, sorry.", "Something broke while I was doing that, sorry.", "I couldn't finish that one."),
    "stopped": ("Stopped.", "Okay, dropped it.", "Alright, I've stopped that."),
    "already_on": ("I'm already on that one.", "Still working on that, I'll tell you when it's done.",
                   "That one's already underway."),
    "timer": ("Your timer is done{who}.", "Time's up{who}.", "That's your timer{who}."),
    "reminder": ("Reminder{who}: {label}.", "Don't forget{who}: {label}.", "You asked me to remind you{who}: {label}."),
    "summary": ("Want a summary?", "Want to hear how it went?", "Shall I sum it up?"),
    "morning": ("Morning{who}.", "Good morning{who}.", "Morning{who}, hope you slept well.", "Hey{who}, you're up early."),
    "afternoon": ("Afternoon{who}.", "Good afternoon{who}.", "Hey{who}, how's the day going?", "Hello again{who}."),
    "evening": ("Evening{who}.", "Good evening{who}.", "Hey{who}, how was the day?", "Hello{who}, ready when you are."),
    "night": ("Still up{who}?", "Late one tonight{who}?", "Hey{who}, burning the midnight oil?", "Quiet hour{who}. What are we doing?"),
    "back": ("Back again.", "That was quick, I'm back.", "And I'm back.", "Right, where were we?"),
}
_used: dict[str, deque[str]] = {}


def pick(kind: str, **words: str) -> str:
    pool = POOLS[kind]
    used = _used.setdefault(kind, deque(maxlen=max(1, len(pool) // 2)))
    choice = random.choice([p for p in pool if p not in used])
    used.append(choice)
    return choice.format(**words) if words else choice.replace("{who}", "").replace("{label}", "")


def part_of_day(now: dt.datetime) -> str:
    h = now.hour
    return "night" if h >= 23 or h < 5 else "morning" if h < 12 else "afternoon" if h < 18 else "evening"


# A little push in a different direction each time; without it a model falls back on its favourite opening.
STYLES = (
    "Start with the answer itself, no opening word.",
    "Sound like you are in the middle of a talk with a friend.",
    "Use one short sentence, then a longer one.",
    "Let a bit of dry humour through, if it fits.",
    "Keep it very plain and quick this time.",
    "React first to what they said in two or three words, then go on.",
    "Use everyday spoken English, with contractions.",
    "Say it the way you'd say it across the table.",
)


def style() -> str:
    return random.choice(STYLES)


ANGLES = (
    "only two to five words, very casual",
    "something natural about the time of day",
    "a light, dry joke that fits the hour or the day of the week",
    "ask what is first today, in your own words",
    "sound pleased to see them, without fuss",
    "a small honest interest in how they are doing",
    "refer lightly to something from the last talk, if there is one",
    "a short nod to something they are working on or enjoy, from what you know about them",
)


def _ago(seconds: float | None) -> str:
    if seconds is None:
        return "you have not talked before"
    if seconds < 900:
        return "you talked a few minutes ago (you were just restarted)"
    if seconds < 7200:
        return "you talked within the last two hours"
    if seconds < 64800:
        return "you talked earlier, some hours ago"
    days = max(1, round(seconds / 86400))
    return f"you last talked about {days} day{'s' if days > 1 else ''} ago"


def _old(path: Path) -> list[str]:
    try:
        return [str(x) for x in json.loads(path.read_text(encoding="utf-8"))][-12:]
    except (OSError, ValueError, TypeError):
        return []


def next_hello(path: Path) -> str:
    """The greeting that was prepared last time, or ""."""
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("text") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def save_next_hello(path: Path, text: str) -> None:
    path.write_text(json.dumps({"text": text}), encoding="utf-8")


async def hello(llm: Any, memory: Any, about: str, path: Path, title: str = "", limit: float = 5.0, later: bool = False) -> str:
    """The first words after starting: new every time, fitting the moment. Falls back on the list above.
    `later` = for the next start, whenever that is."""
    from owen.llm.agent import speakable
    from owen.llm.client import text_of
    now, old = dt.datetime.now(), _old(path)
    try:
        last = memory.last_turn_at()
        gone = None if last is None else time.time() - last
        talk = "\n".join(f"{t['role']}: {t['content'][:160]}" for t in memory.recent_turns(limit=6, max_age_hours=72))
    except Exception:  # noqa: BLE001
        gone, talk = None, ""
    who = f", {title}" if title else ""
    angle = random.choice([a for a in ANGLES if not later or not re.search("time|hour|last talk", a)])     # the hour only when it is the subject, else every hello is about it
    when = f"Now: {now:%A %H:%M} ({part_of_day(now)}). " if "time of day" in angle or "the hour" in angle else ""
    text = ""
    try:
        res = await asyncio.wait_for(llm.chat("fast", [
            {"role": "system", "content": (
                "You are Owen, a personal assistant on the user's laptop: calm, warm, dry humour. You were just started. Say hello "
                "like a person who knows them would: one or two short spoken sentences, 18 words at most. Don't introduce "
                "yourself, don't say your name, don't say how late or early it is unless the time is given below, don't list what you can do, no 'How can I help'. Don't claim anything you don't "
                "know (weather, plans, how their day was). Don't recite their profile. Reply with the greeting only.")},
            {"role": "user", "content": (
                f"{when}{'This is for the next time the laptop starts, you do not know when' if later else _ago(gone)}.\nAbout them: {about[:1200] or 'nothing yet'}\n"
                f"Last talk:\n{talk or '(none)'}\n\nThis time: {angle}.\n"
                "Greetings you used before, say something different:\n" + "\n".join(f"- {g}" for g in old))}],
            essential=False), limit)
        text = speakable(text_of(res)).strip('" ')
    except Exception as e:  # noqa: BLE001 - offline, slow or over budget
        log.info("greeting from the list: %s", type(e).__name__)
    if not text or len(text.split()) > 34 or text in old or re.search(r"\bowen\b", text, re.I):
        if later:
            return ""
        text = pick("back" if gone is not None and gone < 900 else part_of_day(now), who=who)
    try:
        path.write_text(json.dumps([*old, text][-12:]), encoding="utf-8")
    except OSError:
        pass
    return text
