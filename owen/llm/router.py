"""Fast-path router: simple commands map straight to a tool with no LLM call.

Anything not matched here goes to the agent (fast model, which can escalate to smart).
Safety still applies: the agent's run_tool() confirms / notifies / logs as usual.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

WORD_NUMS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
             "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15,
             "twenty": 20, "thirty": 30, "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60,
             "ninety": 90, "a couple of": 2, "a few": 3, "half an": 0.5, "half a": 0.5}
NUM = r"(\d+(?:\.\d+)?|" + "|".join(sorted(map(re.escape, WORD_NUMS), key=len, reverse=True)) + ")"
UNIT = r"(seconds?|secs?|minutes?|mins?|hours?|hrs?)"
SITE_WORDS = {"youtube", "gmail", "google", "github", "facebook", "messenger", "netflix", "chatgpt",
              "outlook", "maps", "claude", "telegram web"}
SELF_SETTINGS = re.compile(r"^(your|owen'?s?) (settings|control (center|centre|panel))$|^(the )?control (center|centre|panel)$")


@dataclass
class Match:
    tool: str
    args: dict = field(default_factory=dict)


def clean(text: str) -> str:
    t = text.lower().strip()
    t = re.sub(r"[.!?,]+$", "", t)
    t = re.sub(r"^[\s,.!?]*((hey|hi|ok|okay)[\s,.!?]+)?owen[\s,.!?]*", "", t)
    t = re.sub(r"[.!?]+\s+", " ", t)
    t = re.sub(r"^(can you |could you |would you |will you |please )+", "", t)
    t = re.sub(r"( for me)?( please)?$", "", t)
    return t.strip()


def to_number(s: str) -> float:
    return float(s) if re.match(r"^\d", s) else float(WORD_NUMS[s])


def to_seconds(n: str, unit: str) -> float:
    v = to_number(n)
    if unit.startswith("h"):
        return v * 3600
    if unit.startswith("m"):
        return v * 60
    return v


def timer_args(seconds: float, label: str = "") -> dict:
    mins, secs = divmod(round(seconds), 60)
    args: dict = {"minutes": mins, "seconds": secs}
    if label:
        args["label"] = label
    return args


Rule = tuple[re.Pattern, Callable[[re.Match], Match | None]]


def _r(pattern: str) -> re.Pattern:
    return re.compile("^(?:" + pattern + ")$")  # group so ^/$ bind every alternative


def _open(m: re.Match) -> Match | None:
    target = m.group(1).strip()
    if SELF_SETTINGS.match(target):
        return Match("open_settings")
    if target.startswith(("the file", "file ", "folder", "my ", "the folder")) or len(target.split()) > 4:
        return None  # files/folders/descriptions need the agent
    target = re.sub(r"^the ", "", target)
    if target in SITE_WORDS or re.search(r"\.(com|org|net|io|dev|ai|co|app|gov|edu)\b", target):
        return Match("open_website", {"site": target})
    return Match("open_app", {"name": target})


def _timer(m: re.Match) -> Match:
    g = m.groupdict()
    label = (g.get("label") or "").strip()
    return Match("set_timer", timer_args(to_seconds(g["n"], g["unit"]), label))


RULES: list[Rule] = [
    # Owen's own settings
    (_r(r"(open|show)( up)? (your settings|owen settings|the control (center|centre|panel)|control (center|centre|panel))"),
     lambda m: Match("open_settings")),
    # volume
    (_r(r"(turn |set )?(the )?(volume|sound) (up|down)( by " + NUM + r"( percent|%)?)?"),
     lambda m: Match("volume", {"action": m.group(4), **({"amount": int(to_number(m.group(6)))} if m.group(6) else {})})),
    (_r(r"turn (it|the volume|the sound) (up|down)"), lambda m: Match("volume", {"action": m.group(2)})),
    (_r(r"(louder|raise the volume|increase( the)? volume)"), lambda m: Match("volume", {"action": "up"})),
    (_r(r"(quieter|softer|lower the volume|decrease( the)? volume)"), lambda m: Match("volume", {"action": "down"})),
    (_r(r"(set |change )?(the )?volume (to |at )?" + NUM + r"( percent|%)?"),
     lambda m: Match("volume", {"action": "set", "amount": int(to_number(m.group(4)))})),
    (_r(r"(mute|silence)( the)?( volume| sound| audio| computer| laptop)?"), lambda m: Match("volume", {"action": "mute"})),
    (_r(r"unmute( the)?( volume| sound| audio| computer| laptop)?"), lambda m: Match("volume", {"action": "unmute"})),
    # media
    (_r(r"(pause|stop)( the)?( music| song| video| playback)?"),
     lambda m: Match("media", {"action": "pause" if m.group(1) == "pause" else "stop"})),
    (_r(r"(resume|continue|unpause|play)( the)?( music| song| video| playback)?"), lambda m: Match("media", {"action": "play"})),
    (_r(r"(next|skip)( this)?( song| track| video)?|play the next( song| track| video)?"), lambda m: Match("media", {"action": "next"})),
    (_r(r"(previous|last|go back a)( song| track| video)?|play the previous( song| track| video)?"),
     lambda m: Match("media", {"action": "previous"})),
    # youtube
    (_r(r"(play|put on|search) (?P<q>.+?) (on|in|from) youtube"), lambda m: Match("play_on_youtube", {"query": m.group("q")})),
    (_r(r"youtube (?P<q>.+)"), lambda m: Match("play_on_youtube", {"query": m.group("q")})),
    (_r(r"(play|put on) (me )?(a |an |any |some )?(?P<q>.*\b(songs?|music|remix(es)?|playlist|album|track|mix))"),
     lambda m: Match("play_on_youtube", {"query": m.group("q")})),
    # timers / reminders
    (_r(r"remind me (in|after) (?P<n>" + NUM[1:-1] + r") (?P<unit>" + UNIT[1:-1] + r")( to| that| about)? ?(?P<label>.*)"), _timer),
    (_r(r"remind me (to |that |about )(?P<label>.+?) in (?P<n>" + NUM[1:-1] + r") (?P<unit>" + UNIT[1:-1] + r")"), _timer),
    (_r(r"(set |start )?(a |an )?timer (for )?(?P<n>" + NUM[1:-1] + r") (?P<unit>" + UNIT[1:-1] + r")"), _timer),
    (_r(r"(set |start )?(a |an )?(?P<n>" + NUM[1:-1] + r")[ -](?P<unit>" + UNIT[1:-1] + r") timer"), _timer),
    (_r(r"(cancel|stop|clear)( all)?( the| my)? (timers?|reminders?)"), lambda m: Match("cancel_timer")),
    (_r(r"(what|which|list)( are)?( my)? (timers|reminders)( are running)?|how (long|much time)( is)? left( on the timer)?"),
     lambda m: Match("list_timers")),
    # open / close
    (_r(r"(open|launch) (the |my )?(?P<p>.+?) project( in (vs ?)?code)?"),
     lambda m: Match("open_project", {"project": m.group("p")})),
    (_r(r"(open|launch|start|run) (.+)"), lambda m: _open(re.match(r"(.+)", m.group(2)))),
    (_r(r"(close|quit|exit|kill) (the )?(.+?)( app| application| window)?"), lambda m: Match("close_app", {"name": m.group(3)})
     if len(m.group(3).split()) <= 3 else None),
    # quick facts
    (_r(r"what(?:'s| is) the time|what time is it|(tell me )?the time"), lambda m: Match("get_datetime")),
    (_r(r"what(?:'s| is) (the )?(date|day)( today)?|what day is it|what(?:'s| is) today(?:'s date)?"), lambda m: Match("get_datetime")),
    (_r(r"(how much )?battery( level| left| status)?( do i have| is left)?|how(?:'s| is) (my |the )?battery"), lambda m: Match("battery")),
    (_r(r"how much (have i|did i|have we) spen[dt]( on ai)?( this month)?|(what(?:'s| is) )?(my )?(ai )?spending( this month)?"),
     lambda m: Match("get_spending")),
    (_r(r"(what(?:'s| is) the )?weather( like)?( today)?( in (?P<city>[a-z .'-]+?))?( today)?|how(?:'s| is) the weather( in (?P<city2>[a-z .'-]+?))?( today)?"),
     lambda m: Match("weather", {"city": (m.group("city") or m.group("city2") or "").strip()} if (m.group("city") or m.group("city2")) else {})),
]


class Router:
    def __init__(self, available: Callable[[str], bool] = lambda name: True, enabled: bool = True):
        self.available = available
        self.enabled = enabled

    def match(self, text: str) -> Match | None:
        if not self.enabled:
            return None
        t = clean(text)
        if not t or " and " in t or " then " in t:  # compound requests go to the agent
            return None
        for pattern, build in RULES:
            m = pattern.match(t)
            if m:
                result = build(m)
                if result and self.available(result.tool):
                    return result
                return None  # matched a rule but can't handle it here: let the agent decide
        return None
