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


_FILLER = {"my", "it", "this", "that", "the", "a", "an", "me", "up", "them", "one", "something", "your", "his",
           "her", "our", "their", "those", "these", "there", "here", "again", "please", "and", "to", "so"}


def _open(m: re.Match) -> Match | None:
    target = m.group(1).strip()
    if SELF_SETTINGS.match(target):
        return Match("open_settings")
    if target.startswith(("the file", "file ", "folder", "my ", "the folder")) or len(target.split()) > 4:
        return None  # files/folders/descriptions need the agent
    target = re.sub(r"^the ", "", target)
    if len(target) < 3 or target in _FILLER:
        return None  # "open my" / "open it" = cut off or a follow-up: let the agent use context
    if target in SITE_WORDS or re.search(r"\.(com|org|net|io|dev|ai|co|app|gov|edu)\b", target):
        return Match("open_website", {"site": target})
    return Match("open_app", {"name": target})


def _press(m: re.Match) -> Match | None:
    from owen.skills.screen import parse_keys  # lazy: keeps the router light
    try:
        parse_keys(m.group("k"))
    except KeyError:
        return None  # "press play" etc. -> let the agent decide
    return Match("press_key", {"key": m.group("k")})


VAGUE_TARGET = re.compile(r"^(it|this|that|this one|that one|(the )?(first|second|third|fourth|fifth|last|next|top|\d+(st|nd|rd|th))( (one|result|video|song|item|chat))?|one|them)$")


def _click(m: re.Match) -> Match | None:
    name = m.group("n").strip()
    if VAGUE_TARGET.match(name):
        return None  # "select the second one" needs to look at the screen -> agent
    return Match("click_on_screen", {"name": name})


def _song(q: str) -> Match | None:
    """"Play any song" names none: the agent knows the user and chooses a real one."""
    vague = re.fullmatch(r"(me |a |an |any |some |the |good |nice |another |one |random )*(songs?|music|videos?|something|anything|tracks?|playlists?)", q.strip())
    return None if vague else Match("play_on_youtube", {"query": q})


def _email(m: re.Match) -> Match | None:
    to = m.group("to").strip()
    if to.startswith(("my ", "the ", "our ")):
        return None  # "my boss" -> the agent can check memory for the address
    args = {"to": to}
    if m.group("sub"):
        args["subject"] = m.group("sub")
    if m.group("svc"):
        args["service"] = m.group("svc")
    return Match("draft_email", args)


def _keep_case(original: str, args: dict) -> dict:
    """Free-text fields (messages, subjects) keep the user's own capitalisation."""
    low = original.lower()
    for key in ("message", "subject"):
        value = args.get(key)
        if isinstance(value, str) and value:
            i = low.find(value)
            if i >= 0:
                args[key] = original[i:i + len(value)]
    return args


_ABS_WHEN = re.compile(r"\b(tomorrow|today|tonight|this (morning|afternoon|evening)|next \w+|on \w+day|"
                       r"(mon|tues|wednes|thurs|fri|satur|sun)day|at \d)", re.I)


def _remind(m: re.Match) -> Match | None:
    """'remind me tomorrow at 8 to call mom' -> a saved reminder that survives restarts."""
    from owen.skills.todo import split_reminder
    what, when = split_reminder(m.group(0))
    if not what or not when or not _ABS_WHEN.search(when):
        return None
    return Match("remind_me", {"text": what, "when": when})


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
    (_r(r"(skip|close|get rid of)( the| this| that| these)? (ads?|adverts?|advertisements?|commercials?)"), lambda m: Match("skip_ad", {})),
    (_r(r"(next|skip)( this)?( song| track| video)?|play the next( song| track| video)?"), lambda m: Match("media", {"action": "next"})),
    (_r(r"(previous|last|go back a)( song| track| video)?|play the previous( song| track| video)?"),
     lambda m: Match("media", {"action": "previous"})),
    # screen: scroll / keys / click
    (_r(r"scroll( the page| it)? (?P<d>up|down)( (?P<a>a bit|a little|a lot|more|a little more|a bit more))?"),
     lambda m: Match("scroll", {"direction": m.group("d"), **({"amount": m.group("a")} if m.group("a") else {})})),
    (_r(r"zoom (?P<s>(the |my )?(whole )?screen )?(?P<d>in|out)( (?P<a>a bit|a little|a lot|more))?( on)?( the (page|screen)| it)?"),
     lambda m: Match("zoom", {"direction": m.group("d"), **({"amount": m.group("a")} if m.group("a") else {}),
                              **({"target": "screen"} if m.group("s") else {})})),
    (_r(r"(reset|undo)( the)? zoom|(back to )?(normal|original) (size|zoom)"), lambda m: Match("zoom", {"direction": "reset"})),
    (_r(r"(?P<d>page) (?P<dir>up|down)"), lambda m: Match("press_key", {"key": f"page {m.group('dir')}"})),
    (_r(r"(go )?(?P<d>up|down) (a bit|a little|a lot|more)"),
     lambda m: Match("scroll", {"direction": m.group("d"), "amount": m.group(3)})),
    (_r(r"(press|hit) (the )?(?P<k>[a-z0-9+ ]{1,25}?)( key| button)?"), _press),
    (_r(r"(click|tap|select|choose|pick)( on)?( the)? (?P<n>.{1,60}?)( button| link| tab)?"),
     _click),
    # telegram
    (_r(r"(tell|send|message|text|telegram) (?P<c>[a-z0-9 .'-]{1,40}?) (on|in|via|through) telegram( that| saying|,)? (?P<msg>.+)"),
     lambda m: Match("send_telegram", {"contact": m.group("c"), "message": m.group("msg")})),
    (_r(r"(send|write) (a )?(telegram )?message to (?P<c>[a-z0-9 .'-]{1,40}?) (on|in|via) telegram( that| saying|,)? (?P<msg>.+)"),
     lambda m: Match("send_telegram", {"contact": m.group("c"), "message": m.group("msg")})),
    (_r(r"(open|go to|show)( the| my)? telegram chat (with|for) (?P<c>.{1,40})|(open|go to) (?P<c2>.{1,40}?) (on|in) telegram"),
     lambda m: Match("open_telegram_chat", {"contact": m.group("c") or m.group("c2")})),
    # spotify
    (_r(r"(play|put on|search( for)?) (?P<q>.+?) (on|in|from) spotify"), lambda m: Match("play_on_spotify", {"query": m.group("q")})),
    # email drafts
    (_r(r"(draft|write|compose|start) (an |a )?(new )?(e-?mail) to (?P<to>[a-z0-9@._ -]{1,60}?)( (on|in|with) (?P<svc>gmail|outlook|hotmail))?( (about|regarding|re) (?P<sub>.+))?"),
     _email),
    # new tab / window on request
    (_r(r"(play|put on|search) (?P<q>.+?) (on|in) youtube (in|on) a new (tab|window)"),
     lambda m: Match("play_on_youtube", {"query": m.group("q"), "new": True})),
    (_r(r"(open|launch) (?P<s>.+?) in a new (tab|window)"), lambda m: Match("open_website", {"site": m.group("s"), "new": True})),
    # youtube
    (_r(r"(search|look|find)( for| up)? (?P<q>.+?) (on|in|from) youtube|search youtube for (?P<q2>.+)"),
     lambda m: Match("search_youtube", {"query": m.group("q") or m.group("q2")})),
    (_r(r"(play|put on) (?P<q>.+?) (on|in|from) youtube"), lambda m: _song(m.group("q"))),
    (_r(r"youtube (?P<q>.+)"), lambda m: Match("play_on_youtube", {"query": m.group("q")})),
    (_r(r"(play|put on) (me )?(a |an |any |some )?(?P<q>.*\b(songs?|music|remix(es)?|playlist|album|track|mix))"),
     lambda m: _song(m.group("q"))),
    # search inside the app in front (never Windows search)
    (_r(r"(search|look|find)( for| up)? (?P<q>.+?) (here|in here|in this (app|window|page)|in it|on this (page|app))"),
     lambda m: Match("search_in_app", {"query": m.group("q")})),
    # timers / reminders
    (_r(r"remind me (in|after) (?P<n>" + NUM[1:-1] + r") (?P<unit>" + UNIT[1:-1] + r")( to| that| about)? ?(?P<label>.*)"), _timer),
    (_r(r"remind me (to |that |about )(?P<label>.+?) in (?P<n>" + NUM[1:-1] + r") (?P<unit>" + UNIT[1:-1] + r")"), _timer),
    (_r(r"(please )?remind me .+"), _remind),
    (_r(r"(good morning( owen)?|brief me|(give me )?(my |the )?(morning|daily) briefing|what('?s| is| does) my day( look)?( like)?( today)?)"),
     lambda m: Match("briefing")),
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


# ---------------------------------------------------------------- windows: where they sit
_IT = r"(it|this|that|this one|this window|that window|the window|the app|this app|everything)"
_SPOT = r"(?P<w>((the )?(top|bottom|upper|lower|buttom) ?(left|right)|(the )?(left|right) ?(top|bottom|upper|lower)|(the )?(left|right|top|bottom|middle|center|centre))( side| half| corner| part)?( of the screen)?)"
_VIDEO = re.compile(r"\b(video|movie|film|clip)\b")


def _app(name: str | None) -> str:
    name = (name or "").strip()
    name = re.sub(r"^(me|us) ", "", name)
    return "" if not name or re.fullmatch(_IT, name) else re.sub(r"^(the|my) ", "", name)


def _apps(text: str) -> list[str]:
    return [a for a in (_app(p) for p in re.split(r",\s*|\s+and\s+|\s*&\s*", text)) if a]


def _show(m: re.Match, action: str) -> Match | None:
    app = _app(m.group("a"))
    if action == "maximize" and _VIDEO.search(app):
        return None                                # a video's own full screen: the agent presses it in the player
    return Match("window", {"action": action, **({"app": app} if app else {})})


LAYOUT_RULES: list[Rule] = [
    (_r(r"(minimi[sz]e|hide) (?P<a>.{1,40}?)( app| window)?|(minimi[sz]e)( (?P<a2>it|this|the window))?"),
     lambda m: Match("window", {"action": "minimize", **({"app": _app(m.group("a"))} if _app(m.group("a")) else {})})),
    (_r(r"(maximi[sz]e|restore|un-?minimi[sz]e) (?P<a>.{1,40}?)( app| window)?|(?P<b>maximi[sz]e|restore)"),
     lambda m: _show(m, "restore" if (m.group(1) or m.group("b") or "").startswith(("restore", "un")) else "maximize")),
    (_r(r"(make|put|set|turn|go|show) (?P<a>.{1,40}?) (to |in |into )?(full ?screen|fullscreen|maximi[sz]ed|bigger|big)( mode)?|"
        r"(go )?full ?screen( mode)?( (?P<a2>.{1,40}))?"),
     lambda m: _show(_Alias(m, "a2"), "maximize")),
    (_r(r"(put |place |move )?(?P<a>.{1,40}?) (on|to|at) (the )?left( side)?,? and (?P<b>.{1,40}?) (on|to|at) (the )?right( side)?"),
     lambda m: Match("arrange_windows", {"apps": [_app(m.group("a")), _app(m.group("b"))], "places": ["left", "right"]})
     if _app(m.group("a")) and _app(m.group("b")) else None),
    (_r(r"(put|move|snap|place|drag|send|throw|stick) (?P<a>.{1,40}?) (to|on|at|in|into|over to) " + _SPOT),
     lambda m: Match("window", {"action": m.group("w"), **({"app": _app(m.group("a"))} if _app(m.group("a")) else {})})),
    (_r(r"(swap|switch|exchange|flip|change|reverse) (the )?(windows|apps|sides|positions|places|screens|"
        r"left and right|right and left)( around| over)?( positions| places| sides)?"),
     lambda m: Match("swap_windows", {})),
    (_r(r"(swap|switch|exchange|flip) (the positions of |places of )?(?P<a>.{1,40}?) (and|with) (?P<b>.{1,40}?)( around| positions| places| sides)?"),
     lambda m: Match("swap_windows", {"first": _app(m.group("a")), "second": _app(m.group("b"))})),
    (_r(r"(put|place|arrange|show|open|set|have) (?P<l>.{3,120}?) (side by side|next to each other|"
        r"(on |in )?(a )?split ?screen|(in |into )?(the |four )*(corners|quarters|a grid|four parts|4 parts))"),
     lambda m: Match("arrange_windows", {"apps": _apps(m.group("l"))}) if len(_apps(m.group("l"))) >= 2 else None),
    (_r(r"split (the )?screen (between|with|for|into) (?P<l>.{3,120})"),
     lambda m: Match("arrange_windows", {"apps": _apps(m.group("l"))}) if len(_apps(m.group("l"))) >= 2 else None),
]


class _Alias:
    """A match whose app is in one of two groups."""

    def __init__(self, m: re.Match, other: str) -> None:
        self.m, self.other = m, other

    def group(self, name: str) -> str | None:
        return self.m.group(name) or (self.m.group(self.other) if name == "a" else None)


class Router:
    def __init__(self, available: Callable[[str], bool] = lambda name: True, enabled: bool = True):
        self.available = available
        self.enabled = enabled

    def match(self, text: str) -> Match | None:
        if not self.enabled:
            return None
        t = clean(text)
        if t and " then " not in t:               # "Spotify and Chrome side by side" is one request, not two
            for pattern, build in LAYOUT_RULES:
                if m := pattern.match(t):
                    result = build(m)
                    if result and self.available(result.tool):
                        return result
                    break
        if not t or " and " in t or " then " in t:  # compound requests go to the agent
            return None
        for pattern, build in RULES:
            m = pattern.match(t)
            if m:
                result = build(m)
                if result and self.available(result.tool):
                    _keep_case(text, result.args)
                    return result
                return None  # matched a rule but can't handle it here: let the agent decide
        return None
