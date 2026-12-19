"""The assistant itself: wires LLM, memory, tools and voice together. Runs on one asyncio loop."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
import time

from typing import Any, Callable

from owen.core import phrases
from owen.core.config import DATA, ROOT
from owen.core.events import EventBus
from owen.core.request import CURRENT, Request, in_background, log_spend
from owen.core.safety import is_yes
from owen.core.state import State, StateBus
from owen.core.tasks import TaskManager, TaskScheduler
from owen.core.timing import Turn, trailing_quiet
from owen.llm.agent import Agent, front_window
from owen.llm.client import LLMClient, text_of
from owen.llm.router import Router
from owen.memory.profile import Profile, find_file
from owen.memory.store import MemoryStore
from owen.skills import _player, modes
from owen.skills._player import Hush
from owen.skills.base import ToolRegistry

log = logging.getLogger("owen.app")


# Whisper spells "Owen" many ways; allow it after up to 3 lead-in words ("hey", "okay so", ...).
# "Open" only counts as the name when punctuation follows ("Open, play music."), so a plain
# "Open YouTube." stays a command, not a wake word.
_WAKE_RE = re.compile(
    r"^\W*(?:[\w']+\W+){0,3}?"
    r"(?:(?:owen|owan|owin|owyn|owain|owenn|owwen|oen|ohen|o'wen|ewan|euan|"
    r"oh\W*wh?[ei]n|o\W+when|o\W+wen|oven|rowan)(?:'?s)?\b\W*"
    r"|open(?:'?s)?\s*[,.!?;:]+\s*)", re.I)

# Mishearings that are also ordinary words ("I win", "or when", "Omen"): they count as the
# name only at the very start of what was heard (after at most "hey/okay").
_WAKE_LOOSE_RE = re.compile(
    r"^\W*(?:(?:hey|hi|ok|okay|oh)\W+)?"
    r"(?:omen|owens|o\W*win|i\W+win|i\W+will\W+win|i\W+went|or\W+when|oh\W+one|all\W+in|"
    r"a\W*win|wen|when|(?:o|au)[wbvmhlr]?[aeiou]+n)(?:'?s)?\b\W*", re.I)      # ... "Oban", "Olen", "Auen"

# "What time is it, Owen?"
_WAKE_END_RE = re.compile(r"^(.*[\w'][,.?!]?)\s+(?:owen|owan|owin|owyn)\W*$", re.I)

# Calling him without his name: "hello, do you hear me?", "wake up", "are you there?"
_CALL_RE = re.compile(
    r"^\W*(?:(?:hey|hi|hello|yo|ok|okay|bro|so|but|and|please)\W+)*(?:(?:are )?you (?:still )?(?:there|awake|listening)|"
    r"(?:can|do|did) you (?:even )?hear me|wake up|(?:can you |please )?(?:listen|talk|speak) to me|i(?:'m| am) (?:talking|calling) (?:to )?you|"
    r"(?:hey|hi|hello|ok|okay) (?:assistant|computer|buddy|my friend))\b\W*", re.I)

# Greetings and filler people put before a command: "okay so now play ..." -> "play ..."
_GREETING_RE = re.compile(
    r"^\W*(?:(?:hey|hi|hello|ok|okay|alright|all right|now|so|and|then|also|um+|uh+|erm|well|"
    r"actually|oh|right|but|yeah|yes|bro|yo)\b\W*)+", re.I)

# Words a real follow-up command starts with. Anything else heard right after media starts
# is most likely the video or ad talking, so it is ignored.
_COMMAND_START = {
    "pause", "stop", "resume", "continue", "unpause", "play", "next", "skip", "previous", "back",
    "go", "open", "close", "volume", "mute", "unmute", "turn", "louder", "quieter", "set", "cancel",
    "search", "put", "find", "show", "what", "what's", "whats", "how", "who", "when", "where",
    "tell", "remind", "send", "write", "read", "check", "never", "nevermind", "that's", "thanks",
    "thank", "no", "yes", "change", "switch", "replay", "restart", "shuffle", "repeat", "can",
    "could", "please", "youtube", "spotify",
    "scroll", "click", "type", "minimize", "maximize", "take", "make", "give", "start", "translate",
    "explain", "summarize", "fix", "run", "save", "copy", "paste", "undo", "redo", "zoom", "lower",
    "raise", "increase", "decrease", "reply", "call", "look", "add", "remove", "delete", "lock",
    "would", "will", "try",
}


def split_wake(text: str) -> str | None:
    """'Hey Owen, open YouTube.' -> 'open YouTube.'; 'Owen.' -> ''; no wake phrase -> None."""
    m = _WAKE_RE.match(text or "")
    if m:
        rest = text[m.end():].strip()
        again = split_wake(rest) if rest else None               # "Owen. Owen, Owen! Do you hear me?"
        return rest if again is None else again
    if called := _called(text or ""):
        return called[0]
    if (m := _WAKE_END_RE.match(text or "")) and _first_word(strip_greeting(m[1])) in _COMMAND_START | _QUESTION_START:
        return m[1].strip()
    m = _WAKE_LOOSE_RE.match(text or "")
    if not m:
        return None
    rest = text[m.end():].strip()
    # "When" / "all in" / "I win" alone or followed by a real command count; "when is the match" doesn't.
    if not rest:
        return rest
    return rest if _first_word(rest) in _COMMAND_START else None


def _first_word(text: str) -> str:
    return (re.findall(r"[\w']+", text.lower()) or [""])[0]


def _called(text: str) -> tuple[str] | None:
    """Called without the name? Then (what else was said,)."""
    rest, n = text, 0
    while m := _CALL_RE.match(rest):
        rest, n = rest[m.end():], n + 1
    if not n:
        return None
    rest = strip_greeting(rest)
    if not rest:
        return ("",)
    if (again := split_wake(rest)) is not None:
        return (again,)
    if _first_word(rest) in _COMMAND_START | _QUESTION_START:
        return (rest,)
    return ("",) if len(rest.split()) <= 3 else None             # "wake up bro"; not "wake up to a new kind of coffee"


# Words that tell somebody to do something on a laptop. Such a sentence, said without the name, may be for Owen.
_DO = frozenset("play pause stop open close search find show tell remind send write read check type scroll click make start "
                "translate explain summarize turn set give look skip zoom".split())
_ASK = re.compile(r"^(?:can|could|would|will) you\b|^(?:please|i want you to|i need you to|help me)\b", re.I)


def may_be_for_me(text: str) -> bool:
    """Worth asking a small model whether it was meant for Owen? Everything else stays on the laptop, unread by anyone."""
    plain = strip_greeting(text)
    return 2 <= len(plain.split()) <= 16 and (_first_word(plain) in _DO or _ASK.match(plain) is not None)


def strip_greeting(text: str) -> str:
    """'Hey, open YouTube' -> 'open YouTube' (used for commands spoken without the name)."""
    return _GREETING_RE.sub("", text or "", count=1).strip()


def starts_media(tools_run: list[tuple[str, dict]]) -> bool:
    """True if one of these tools started audio/video (a song, a video, YouTube, Spotify)."""
    for name, args in tools_run:
        if name == "play_on_youtube" or (name == "media" and args.get("action") in ("play", "next", "previous")):
            return True
        target = " ".join(str(v) for v in args.values()).lower()
        if name in ("open_website", "open_app") and any(w in target for w in ("youtube", "spotify", "music")):
            return True
    return False


def decides_sound(tools: list[tuple[str, dict]]) -> bool:
    """Did the user just decide what should (not) play? Then the old sound must not come back by itself."""
    return any(n in ("play_on_youtube", "play_on_spotify", "focus_mode") or (n == "media" and a.get("action") in ("pause", "stop"))
               for n, a in tools)


SILENT_TOOLS = frozenset({
    "open_app", "open_website", "media", "volume", "brightness", "scroll", "press_key", "window", "arrange_windows", "swap_windows",
    "play_on_spotify", "play_on_youtube", "search_youtube", "skip_ad", "zoom", "dark_mode", "quick_setting", "browser_open",
})
# Fast-path tools whose commands have a fixed wording, so Whisper alone is reliable and instant.
SURE_TOOLS = frozenset({"scroll", "volume", "media", "skip_ad", "zoom", "get_datetime", "battery", "list_timers", "cancel_timer",
                        "briefing", "get_spending"})
_QUESTION_START = {"what", "what's", "whats", "how", "how's", "is", "are", "does", "do", "which",
                   "who", "when", "where", "why", "can", "could", "tell"}
_TROUBLE_RE = re.compile(
    r"\b(error|sorry|couldn't|could not|can't|cannot|unable|failed|not found|no such|didn't|won't|stuck|stopped|"
    r"which one|did you mean|not installed)\b", re.I)


def quiet_ack(text: str, reply: str, tools_run: list[tuple[str, dict]],
              silent: frozenset[str] | set[str] = SILENT_TOOLS) -> bool:
    """True when a chime is enough: a simple action that worked, and you didn't ask a question.
    Errors, questions back, and answers to your questions are always spoken, and so is any longer reply:
    it says more than "done" (2026-12-17: "... tell me which video you want" was only a beep)."""
    if not tools_run or any(name not in silent for name, _ in tools_run):
        return False
    words = re.findall(r"[\w']+", strip_greeting(text).lower())
    if not words or words[0] in _QUESTION_START or text.rstrip().endswith("?"):
        return False
    return not ("?" in reply or len(reply.split()) > 10 or _TROUBLE_RE.search(reply))


def looks_like_command(text: str, router: Router | None = None) -> bool:
    """Is this something said TO Owen (vs. a video/ad playing in the background)?"""
    if split_wake(text) is not None:
        return True
    plain = strip_greeting(text)
    if router is not None and router.match(plain):
        return True
    words = re.findall(r"[\w']+", plain.lower())
    return bool(words) and words[0] in _COMMAND_START and len(words) <= 12


def announce_text(title: str, status: str, result: str) -> str:
    """What Owen says when a background job ends. The first line of the result is the headline."""
    head = (result or "").strip().splitlines()[0][:160] if (result or "").strip() else ""
    if status == "done":
        return f"{title} is done. {head + '. ' if head else ''}".replace("..", ".") + phrases.pick("summary")
    if status == "failed":
        return f"{title} failed. {head}".strip()
    return f"{title} was {status}."


class Owen:
    profile: Profile | None = None
    _latest: Request | None = None               # what the user asked last

    def __init__(self, cfg: dict, bus: StateBus | None = None) -> None:
        self.cfg = cfg
        self.bus = bus or StateBus()
        self.llm = LLMClient(cfg["llm"], DATA / "usage.jsonl")
        self.llm.on_budget_warning = self.bus.notify
        self.memory = MemoryStore(DATA / "owen.memory.db")
        self.profile = Profile(find_file(cfg, ROOT, DATA), DATA / "profile.json", self.llm)
        self.tools = ToolRegistry()
        self.events = EventBus()
        self.tasks = TaskScheduler(self.events)
        self.jobs = TaskManager(self.events)
        self.background: list = []   # async loop factories from skills (reminder watcher, ...)
        self._bg_started = False
        self.skill_context = {"llm": self.llm, "memory": self.memory, "cfg": cfg, "profile": self.profile,
                              "events": self.events, "tasks": self.tasks, "jobs": self.jobs,
                              "tools": self.tools, "confirm": self.confirm, "notify": self.notify,
                              "background": self.background, "routines": DATA / "routines.db"}
        self.tools.discover(context=self.skill_context)
        self.routines = self.skill_context.get("routine_store")
        self.last_talk_end = float("-inf")   # when the last conversation ended (attentive window)
        self.router = Router(available=lambda n: self.tools.get(n) is not None,
                             enabled=cfg.get("skills", {}).get("router_fast_path", True))
        self.on_open_settings: Callable[[], None] | None = None   # set by the GUI (thread-safe signal)
        self.events.subscribe("reminder", self._on_reminder)
        self.events.subscribe("task_done", self._on_task_done)
        self.events.subscribe("alert", self._on_alert)
        self.events.subscribe("open_settings", self._on_open_settings)
        self._speech = asyncio.Lock()
        self._early: Any = None              # (samples, text, better text in the making) from the last pause
        self._turn: Turn | None = None       # where the time of the current spoken request goes
        self._marks: dict[str, float] = {}   # step -> when, for steps done during the pause
        self._recording = False
        self._barge = None                   # echo canceller; keeps what it learned about the room
        self.interrupted = False             # the user talked over the last thing Owen said
        self._work: asyncio.Task | None = None   # the request being worked on
        self.hush = Hush(cfg.get("voice", {}).get("pause_media", True))     # quiet while the user talks to him
        self.duck: Any = None                # other sound lower while Owen talks (voice mode)
        self._duck_later: asyncio.Task | None = None
        self.voice_mode = False
        self.agent = Agent(self.llm, self.tools, self.memory, cfg, confirm=self.confirm, notify=self.notify)
        self.agent.profile = self.profile
        self.agent.jobs = self.jobs
        self._jobs_open: list[Request] = []  # requests that went to the background
        self._news: list[tuple[str, Request]] = []              # their results, not told yet
        self._asks: list[tuple[str, Any]] = []                  # their questions: (action, future answer)
        self.attention = threading.Event()   # news or a question is waiting for a quiet moment
        self.stopping = threading.Event()
        self.mic_muted = threading.Event()   # user toggle from the tray
        self.ptt = threading.Event()         # push-to-talk pressed
        self.hotkey = None
        self.mic = self.wake = self.stt = self.tts = None
        self.loop: asyncio.AbstractEventLoop | None = None

    # ---------- shared ----------
    @property
    def vcfg(self) -> dict:
        return self.cfg.get("voice", {})

    @property
    def title(self) -> str:
        return self.cfg.get("assistant", {}).get("user_title") or ""

    def stop(self) -> None:
        """Thread-safe: ask everything to wind down."""
        self.stopping.set()
        if self.tts:
            self.tts.stop_event.set()
        if self.loop and self.loop.is_running():
            self.loop.call_soon_threadsafe(lambda: None)

    async def handle(self, text: str) -> str:
        """Simple commands go straight to a tool (no LLM call); everything else goes to the agent."""
        name = self._routine(text)
        if name:
            log.info("routine trigger: %s", name)
            return await self.agent.direct(text, "run_routine", {"name": name})
        m = self.router.match(text) or self.router.match(strip_greeting(text))    # "now open YouTube"
        if m:
            log.info("fast path: %s %s", m.tool, m.args)
            return await self.agent.direct(text, m.tool, m.args)
        return await self.agent.respond(text)

    def _routine(self, text: str) -> str | None:
        """Name of a saved routine this phrase triggers ("good night"), or None."""
        try:
            return self.routines.match_trigger(text) if self.routines else None
        except Exception:   # a broken db must never block normal commands
            log.exception("routine match failed")
            return None

    async def _on_reminder(self, label: str = "", timer_id: int = 0) -> None:
        who = f", {self.title}" if self.title else ""
        text = phrases.pick("reminder", who=who, label=label) if label else phrases.pick("timer", who=who)
        self.bus.notify(text)
        if self.voice_mode and self.tts:
            before = self.bus.state
            await self.say(text)
            self.bus.set(before if before != State.SPEAKING else State.IDLE)
        else:
            print(f"\nowen> {text}")

    async def _on_task_done(self, id: int = 0, title: str = "", status: str = "done",  # noqa: A002
                            result: str = "") -> None:
        """Announce a finished background job, but only once Owen is idle (never mid-sentence)."""
        await self._on_alert(announce_text(title, status, result))

    async def _on_alert(self, text: str = "") -> None:
        """Proactive alert: always a toast; spoken once Owen is idle, unless focus/gaming mode is on."""
        if not text:
            return
        self.bus.notify(text)
        if modes.STATE.quiet:
            log.info("alert kept quiet (focus/gaming mode)")
            return
        if not (self.voice_mode and self.tts):
            print(f"\nowen> {text}")
            return
        for _ in range(600):                    # wait up to ~5 min for a quiet moment
            if self.bus.state in (State.IDLE, State.ERROR) or self.stopping.is_set():
                break
            await asyncio.sleep(0.5)
        if not self.stopping.is_set():
            await self.say(text)
            self.bus.set(State.IDLE)

    def _on_open_settings(self) -> None:
        if self.on_open_settings:
            self.on_open_settings()
        else:
            print("owen> The Control Center needs the GUI: run `python main.py` without --text.")

    async def notify(self, text: str) -> None:
        """🟡 tools: say what we're about to do."""
        req = CURRENT.get()
        if in_background():                  # the user is busy with something else: don't talk into it
            print(f"  · {text}")
            return
        if req:
            req.said = True
        if self.voice_mode:
            await self.say(text, State.SPEAKING)
            self.bus.set(State.THINKING)
        else:
            print(f"owen> {text}")

    async def confirm(self, summary: str) -> bool:
        """🔴 tools: read the exact action aloud, go amber, wait for a spoken yes (2 tries, default no)."""
        if not self.voice_mode:
            ans = await asyncio.to_thread(input, f"owen> {summary} {phrases.pick('confirm')} [yes/no] ")
            return is_yes(ans)
        req = CURRENT.get()
        if req and req.detached:             # ask when the user isn't in the middle of something, and say what it's about
            answer = asyncio.get_running_loop().create_future()
            self._asks.append((f"About {req.text[:80]!r}: {summary}", answer))
            self.attention.set()
            return await answer
        if req:
            req.busy = True
        try:
            return await self._ask(summary)
        finally:
            if req:
                req.busy = False

    async def _ask(self, summary: str) -> bool:
        self.bus.set(State.CONFIRMING)
        prompt = f"{summary} {phrases.pick('confirm')}"
        try:
            for attempt in range(2):
                await self.say(prompt, State.CONFIRMING, private=attempt == 0)
                text = await self.listen(start_timeout=5.0, state=State.CONFIRMING)
                if text:
                    return is_yes(text)          # any clear answer that isn't yes counts as no
                prompt = phrases.pick("yes_or_no")
            await self.say(phrases.pick("no_answer"), State.CONFIRMING)
            return False
        finally:
            self.bus.set(State.THINKING)

    # ---------- text mode ----------
    def _start_background(self) -> None:
        """Start skill background loops (once) on the running event loop."""
        if self._bg_started:
            return
        self._bg_started = True
        self.profile.keep_fresh()
        loop = asyncio.get_running_loop()
        for factory in self.background:
            try:
                loop.create_task(factory())
            except Exception as e:  # noqa: BLE001
                log.warning("background task failed to start: %s", e)

    async def _hello(self) -> str:
        """A new greeting each time; the agent knows it, so "good, and you?" makes sense. The one prepared last time
        starts at once, also when the laptop has no internet yet."""
        text = phrases.next_hello(DATA / "next_hello.json") if self.tts else ""
        if not text or not self.tts.has(text):
            text = await phrases.hello(self.llm, self.memory, self.profile.brief, DATA / "greetings.json", self.title)
        self.agent.opened_with = text
        return text

    async def _get_ready(self, used: str = "") -> None:
        """Quietly, after the start: the sounds he needs often, and the next greeting."""
        await self.tts.keep_ready([*phrases.POOLS["called"], *phrases.POOLS["working"]])
        if not self.cfg.get("assistant", {}).get("greet_on_start", True):
            return
        await asyncio.sleep(20)
        try:
            text = await phrases.hello(self.llm, self.memory, self.profile.brief, DATA / "greetings.json", self.title, later=True)
            if text:
                await self.tts.keep(text)
                phrases.save_next_hello(DATA / "next_hello.json", text)
            if used and used != text:
                self.tts.forget(used)
        except Exception as e:  # noqa: BLE001 - offline: the next start makes one itself
            log.info("next greeting not prepared: %s", type(e).__name__)

    async def run_text(self) -> None:
        self.loop = asyncio.get_running_loop()
        self._start_background()
        print(f"owen> {await self._hello()}  (type 'quit' to exit)")
        while not self.stopping.is_set():
            try:
                text = (await asyncio.to_thread(input, "you> ")).strip()
            except (EOFError, KeyboardInterrupt):
                break
            if text.lower() in {"quit", "exit", "bye"}:
                break
            if text:
                req = Request(text)
                token = CURRENT.set(req)          # one request: its own screen budget and cost line
                try:
                    print(f"owen> {await self.handle(text)}")
                finally:
                    CURRENT.reset(token)
                    log_spend(req)

    # ---------- voice mode ----------
    async def say(self, text: str, state: State = State.SPEAKING, private: bool = False) -> None:
        if not text or self.stopping.is_set():
            return
        # Log both sides of the conversation, but never a confirm prompt (it can hold a message's text).
        log.info("owen said: %s", "(asked you to confirm an action)" if private else text)
        async with self._speech:             # reminders and replies never talk over each other
            self.bus.set(state)
            self.tts.stop_event.clear()
            self.interrupted = False
            barge = self._watch_for_user(state, text)
            self.mic.muted.set()             # don't take our own voice for a command
            started_before = self.tts.on_start

            def started(*a: Any) -> None:   # on the sound thread: the first sound of this reply
                self._timed("voice")
                if started_before:
                    started_before(*a)
            self.tts.on_start = started
            lowering = self._duck_down()     # music goes down while the first sentence is being fetched
            self.tts.on_sentence = getattr(self.bus, "said", None)     # his caption, sentence by sentence
            try:
                await self.tts.speak(text)
            finally:
                self.tts.on_start = started_before
                if said := getattr(self.bus, "said", None):
                    said("")
                if lowering is not None:
                    self._duck_later = asyncio.create_task(self._duck_up(lowering))
                if not self.interrupted:     # room echo lingers briefly after playback; stay deaf a bit longer
                    await asyncio.sleep(float(self.vcfg.get("echo_tail_seconds", 0.45)))
                self.last_said, self.last_said_at = text, time.monotonic()
                self.mic.on_frame = None
                self.mic.clear()
                if self.interrupted and barge:
                    self.mic.push(barge.heard())     # the words that cut Owen off belong to the next command
                self.mic.muted.clear()
                if barge:
                    barge.ref.end()
                self.bus.level(0.0)

    def _duck_down(self):  # noqa: ANN202 - Future | None
        """Lower the other sound for this reply; a pending 'back up' from the last reply is called off."""
        duck = getattr(self, "duck", None)
        if duck is None:
            return None
        if (later := getattr(self, "_duck_later", None)) and not later.done():
            later.cancel()
        return duck.down()

    async def _duck_up(self, lowering, after: float = 0.7) -> None:  # noqa: ANN001
        """The sound comes back a moment after Owen stops, so it doesn't bounce between two replies."""
        try:
            await asyncio.wrap_future(lowering)
            await asyncio.sleep(after)
        except asyncio.CancelledError:
            return                           # Owen talks again: it stays down
        await asyncio.wrap_future(self.duck.up())

    def _watch_for_user(self, state: State, saying: str = ""):  # noqa: ANN202
        """While Owen talks, listen for the user talking over him (his own voice is subtracted)."""
        if state == State.CONFIRMING or not self.vcfg.get("barge_in", True) or self.mic_muted.is_set():
            return None                      # a confirm question is always read to the end
        try:
            if self._barge is None:
                from owen.voice.aec import BargeIn
                loop = getattr(self, "_loopback", None)
                self._barge = BargeIn(float(self.vcfg.get("min_speech_rms", 0.01)), played=loop.played if loop else None)
            barge = self._barge
            barge.reset()
            self.tts.on_start = barge.ref.begin
            from owen.voice.interrupt import Listener

            def cut(why: str) -> None:
                if self.interrupted:
                    return
                self.interrupted = True
                self.tts.stop_event.set()
                barge.ref.cut()
                log.info("stopped talking: %s", why)
            words = Listener(barge, self.stt, saying, lambda heard: cut(f"you said {heard!r}" if heard else "you interrupted me"))

            def on_frame(frame, heard_at: float) -> None:  # noqa: ANN001 - on the audio thread
                try:
                    if self.interrupted:
                        barge.feed(frame, heard_at)
                    elif barge.ref.active:
                        if barge.feed(frame, heard_at):
                            words.loud()         # loud enough: cut, unless the words are only Owen's own
                        else:
                            words.frame()        # too soft to be sure: read the words
                except Exception:  # noqa: BLE001 - never break the microphone
                    self.mic.on_frame = None
                    log.exception("barge-in")
            self.mic.on_frame = on_frame
            return barge
        except Exception:  # noqa: BLE001
            log.exception("barge-in unavailable")
            return None

    async def listen(self, start_timeout: float, state: State = State.LISTENING) -> str:
        """Record one utterance and transcribe it. Returns '' if nothing usable was said."""
        self.bus.set(state)
        self._early = None
        self._marks = {}
        ahead = state == State.LISTENING
        from owen.voice.pieces import Pieces
        show = getattr(self.bus, "words", None) if ahead else None
        live = self._live = self._open_live(show) if ahead else None
        # With live hearing the service writes the caption word by word; the cloud ears are only its backup.
        pieces = self._pieces = Pieces(self._write_down, self._hear_piece if ahead and not live else None,
                                       None if live else show)
        if show:
            show("")
        try:
            return await self._listen(state, start_timeout, pieces, live)
        finally:
            self._live = None
            if live:
                live.stop()                     # the service bills while the connection is open

    def _open_live(self, show: Callable[[str], None] | None) -> Any:
        """Start hearing this request live (None when it is off, has no key, or Owen has no loop)."""
        from owen.voice import live as livemod
        loop = getattr(self, "loop", None)
        if not self.vcfg.get("live_ears", True) or not loop or not livemod.available():
            return None
        try:
            from owen.voice.live_usage import LiveUsage
            key = os.environ[livemod.KEY].strip()
            usage = LiveUsage(DATA / "live_usage.json")
            if usage.refused_lately(key):            # out of credit / wrong key: don't wait on it every time
                return None
            name = self.cfg.get("assistant", {}).get("name", "Owen")
            live = livemod.Live(loop, key, on_text=show,
                                terms=livemod.keyterms(self.vcfg.get("stt_vocabulary"), name),
                                on_billed=lambda s: usage.add(key, s),
                                on_problem=lambda text: self._live_problem(usage, key, text))
            live.start()
            return live
        except Exception:  # noqa: BLE001 - hearing must never break
            log.exception("live hearing")
            return None

    def _live_problem(self, usage: Any, key: str, text: str) -> None:
        """The live service refused the key (or accepts it again): remember it, and tell the user once."""
        had = usage.report(key).get("problem")
        usage.problem(key, text)
        if text and not had:
            log.warning("live hearing: %s", text)
            self.bus.notify(f"{text}. Make a new AssemblyAI account or add credit, then paste the key in the "
                            "Control Center (Keys). Until then I hear you with the cloud ears.")

    async def _listen(self, state: State, start_timeout: float, pieces: Any, live: Any) -> str:
        v = self.vcfg
        ahead = state == State.LISTENING
        audio = await asyncio.to_thread(
            self._record, silence_s=v.get("silence_seconds", 1.0), max_s=v.get("max_record_seconds", 60),
            start_timeout_s=start_timeout, min_rms=v.get("min_speech_rms", 0.01),
            give_way=self.attention.is_set if state == State.LISTENING else None,
            complete=lambda a: self._whole_command(a, ahead))
        recorded = time.monotonic()
        self.bus.level(0.0)
        if audio is None:
            return ""
        turn = None
        if state == State.LISTENING:
            quiet = trailing_quiet(audio, self._end_level())
            turn = self._turn = Turn(spoke_s=len(audio) / 16000 - quiet, stopped=recorded - quiet)
            turn.mark("recorded", recorded)
            self.bus.set(State.THINKING)
            if not getattr(self.stt, "ready", True) and live:          # just started: the live ears are enough
                text = await live.settle()
                if text:
                    turn.mark("ears")
                    return self._drop_echo(text)
            if not getattr(self.stt, "ready", True) and v.get("cloud_ears", True):     # just started: the other ear is enough
                from owen.voice.ears import hear
                text = await hear(self.llm, audio, self._situation())
                if text is not None:
                    return self._drop_echo(text)
        early = self._early
        if early and self._still_quiet(audio, early[0]):       # already worked out during the pause
            text, better = early[1], early[2]
            if turn:
                turn.mark("laptop", self._marks.get("laptop", recorded))
            if better is not None:
                text = await asyncio.wrap_future(better)
                if turn and "ears" in self._marks:
                    turn.mark("ears", self._marks["ears"])
                return self._drop_echo(text)
        else:
            text = await asyncio.to_thread(pieces.add, audio)      # only what came after the last pause
            if turn:
                turn.mark("laptop")
        # Don't rush: if the sentence stops on "and" / "the" / "um", the user is still thinking - keep listening.
        from owen.voice.stt import looks_unfinished
        for _ in range(int(v.get("max_continuations", 2))):
            if not looks_unfinished(text):
                break
            more = await asyncio.to_thread(
                self._record, silence_s=v.get("silence_seconds", 1.0), max_s=v.get("max_record_seconds", 60),
                start_timeout_s=float(v.get("continue_wait_seconds", 2.5)), min_rms=v.get("min_speech_rms", 0.01))
            if more is None:
                break
            import numpy as np
            audio = np.concatenate([audio, np.zeros(1600, dtype=audio.dtype), more])
            text = await asyncio.to_thread(pieces.add, audio)
            if turn:
                quiet = trailing_quiet(more, self._end_level())
                turn.marks["stopped"] = time.monotonic() - quiet     # the wait starts after the last words
                turn.spoke_s = len(audio) / 16000 - quiet
                turn.mark("recorded")
                turn.mark("laptop")
        self.bus.level(0.0)
        if state == State.CONFIRMING:        # a yes must come from the user's mouth, never from a model's guess
            return self._drop_echo(text)
        text = await self._understand(audio, text, pieces)
        if turn and "ears" in self._marks:
            turn.mark("ears", self._marks["ears"])
        return self._drop_echo(text)

    def _write_down(self, audio, earlier: str) -> str:  # noqa: ANN001 - recording thread or a worker thread
        """The laptop's text of one piece; `earlier` = the pieces before it, so names and the sentence carry on."""
        if after := getattr(self.stt, "transcribe_after", None):
            return after(audio, earlier)
        return self.stt.transcribe(audio)

    def _hear_piece(self, audio, earlier: str, said: str):  # noqa: ANN001, ANN202 - returns Future | None
        """Start the cloud ears on one piece while the user goes on talking. Not for fixed commands ("scroll
        down"): the laptop hears those right, and they must not wait."""
        from owen.voice.interrupt import is_stop
        whole = f"{earlier} {said}".strip()
        loop = getattr(self, "loop", None)
        if not self.vcfg.get("cloud_ears", True) or not loop or self._is_simple(whole) or is_stop(whole):
            return None
        from owen.voice.ears import hear

        async def job() -> str | None:
            situation = self._situation()
            if earlier:
                situation += f"\nEarlier in this same request the user said: {earlier}"
            got = await hear(self.llm, audio, situation, name=self.cfg.get("assistant", {}).get("name", "Owen"))
            self._marks["ears"] = time.monotonic()
            return got
        return asyncio.run_coroutine_threadsafe(job(), loop)

    def _timed(self, step: str) -> None:
        """The reply to the current request is heard now: log where its time went (once)."""
        turn = getattr(self, "_turn", None)
        if turn and not turn.done and "answer" in turn.marks:
            turn.mark(step)
            turn.done = True
            log.info(turn.line())

    def _end_level(self) -> float:
        """Below this the recorder counts the sound as quiet (the same rule as record_utterance)."""
        need = float(self.vcfg.get("min_speech_rms", 0.01))
        if adapt := getattr(getattr(self, "mic", None), "threshold", None):
            need = adapt(need)
        return need * 0.6

    def _whole_command(self, audio, ahead: bool = False) -> bool | float:  # noqa: ANN001 - recording thread
        """Asked in a pause: is this already everything? True for a simple command ("scroll down"). A finished
        sentence needs only a short wait more; with `ahead`, the careful hearing starts during that wait."""
        from owen.voice.interrupt import is_stop
        from owen.voice.stt import looks_unfinished
        if not getattr(self.stt, "ready", True):
            return False
        try:
            pieces = getattr(self, "_pieces", None)
            text = pieces.add(audio) if pieces else self.stt.transcribe(audio)
            if (marks := getattr(self, "_marks", None)) is not None:
                marks["laptop"] = time.monotonic()
            if self._is_simple(text) or is_stop(text) or (len(text.split()) <= 2 and is_yes(text)):
                self._early = (len(audio), text, None)
                return True
            if not text or looks_unfinished(text):
                return False
            if not ahead or not self.loop:
                return False                     # a confirm question: no hurry
            self._early = (len(audio), text,
                           asyncio.run_coroutine_threadsafe(self._understand(audio, text, pieces), self.loop))
            self.loop.call_soon_threadsafe(self.agent.prefetch, text)
            return float(self.vcfg.get("finished_silence_seconds", 1.2))
        except Exception:  # noqa: BLE001
            return False

    def _still_quiet(self, audio, n: int) -> bool:  # noqa: ANN001
        """Nothing more was said after the first n samples."""
        from owen.voice.audio import FRAME, rms
        need = float(self.vcfg.get("min_speech_rms", 0.01))
        if adapt := getattr(getattr(self, "mic", None), "threshold", None):
            need = adapt(need)
        return all(rms(audio[i:i + FRAME]) < need for i in range(n, len(audio), FRAME))

    def _is_simple(self, text: str) -> bool:
        """Commands with a fixed form: if Whisper heard one of these, it heard right."""
        m = self.router.match(strip_greeting(split_wake(text) or text)) if text else None
        return bool(m) and m.tool in SURE_TOOLS

    async def _understand(self, audio, text: str, pieces: Any = None) -> str:  # noqa: ANN001
        """Whisper's text, improved by the model that hears the recording and knows the situation. With `pieces`,
        the cloud already heard each piece while the user was talking: only its answers are put together."""
        from owen.voice.interrupt import is_stop
        live = getattr(self, "_live", None)
        if text and (self._is_simple(text) or is_stop(text)):
            return text
        better = None
        if live is not None:
            better = await live.settle() or None
            if better is not None and hasattr(self, "_marks"):
                self._marks["ears"] = time.monotonic()
        if better is not None:
            pass
        elif not text or not self.vcfg.get("cloud_ears", True):
            return text
        elif pieces is not None and any(job is not None for job in pieces.cloud):
            better = await pieces.better(len(pieces.texts))
        else:
            from owen.voice.ears import copied, hear
            situation = self._situation()
            better = await hear(self.llm, audio, situation,
                                name=self.cfg.get("assistant", {}).get("name", "Owen"))
            if hasattr(self, "_marks"):
                self._marks["ears"] = time.monotonic()
            if better and copied(better, text, situation):
                log.info("ears wrote down an earlier sentence, not this audio: %r (laptop heard %r) - ignored",
                         better, text)
                better = None
        if better and better != text:
            log.info("ears: %r (laptop heard %r)", better, text)
        from owen.voice.ears import differs
        # Neither is always right: the brain sees both and takes the one that makes sense.
        self.agent.also_heard = text if better and differs(better, text) else ""
        return text if better is None else better

    def _situation(self) -> str:
        lines = []
        if where := front_window():
            lines.append(f"Window in front: {where}")
        if names := self.vcfg.get("stt_vocabulary"):
            lines.append("Names the user uses: " + (", ".join(map(str, names)) if isinstance(names, list) else str(names)))
        if self.profile and self.profile.names:
            lines.append("Names from the user's life that may come up: " + self.profile.names)
        for t in self.memory.recent_turns(limit=4, max_age_hours=1):
            lines.append(f"{'User' if t['role'] == 'user' else 'Assistant'} said: {t['content'][:200]}")
        return "\n".join(lines)

    def _drop_echo(self, text: str) -> str:
        """Ignore speech that is only Owen's own last reply picked up by the mic."""
        from owen.voice.stt import is_echo
        said = getattr(self, "last_said", "")
        if text and said and time.monotonic() - getattr(self, "last_said_at", 0.0) < 6 and is_echo(text, said):
            log.info("ignored my own voice: %s", text)
            return ""
        return text

    def _record(self, **kw):  # noqa: ANN202 - returns ndarray | None
        from owen.voice.stt import record_utterance
        self._recording = True
        mic = self.mic
        if live := getattr(self, "_live", None):       # the live service hears every frame too
            from owen.voice.live import Tap
            mic = Tap(mic, live.feed)
        try:
            return record_utterance(mic, on_level=self.bus.level, **kw)
        finally:
            self._recording = False

    def _hear_stop(self, done: threading.Event) -> None:
        """While Owen is working (not talking): "stop" ends the work. Runs on its own thread, laptop only."""
        from owen.voice.interrupt import is_stop
        from owen.voice.stt import record_utterance

        def away() -> bool:
            return done.is_set() or self._recording or self.mic.muted.is_set() or self.mic_muted.is_set()
        while not done.is_set():
            if away():
                done.wait(0.05)
                continue
            try:
                audio = record_utterance(self.mic, silence_s=0.3, max_s=3, start_timeout_s=1, cancel=away,
                                         min_rms=float(self.vcfg.get("min_speech_rms", 0.01)), check_after_s=0.3,
                                         complete=lambda a: is_stop(self.stt.quick(a)))
                if audio is not None and not done.is_set() and is_stop(self.stt.quick(audio)):
                    log.info("you said stop: ending what I'm doing")
                    if self._work and not self._work.done():
                        self.loop.call_soon_threadsafe(self._work.cancel)
                    return
            except Exception:  # noqa: BLE001
                log.exception("listening for stop")
                return

    def _wait_for_wake(self) -> bool:
        """Blocking: feed mic frames to the wake-word model until it fires or we stop."""
        while not self.stopping.is_set():
            if self.ptt.is_set():
                self.ptt.clear()
                return True
            if self.attention.is_set():
                return True
            frame = self.mic.read(timeout=0.2)
            if frame is None or self.mic_muted.is_set() or self.wake is None:
                continue
            if self.wake.detect(frame):
                return True
        return False

    def push_to_talk(self) -> None:
        """Hotkey pressed (any thread): start a conversation as if the wake word was heard.
        While Owen is talking or working it means "stop, listen to me"."""
        if self.bus.state in (State.SPEAKING, State.THINKING) and not self.mic_muted.is_set():
            log.info("hotkey: stopping what I'm doing")
            if self.tts:
                self.tts.stop_event.set()
            if self._work and not self._work.done() and self.loop:
                self.loop.call_soon_threadsafe(self._work.cancel)
            return
        if self.bus.state in (State.IDLE, State.ERROR) and not self.mic_muted.is_set():
            self.ptt.set()

    def start_hotkey(self, combo: str | None = None) -> bool:
        """(Re)register the push-to-talk hotkey. Safe to call again when the setting changes."""
        from owen.core.hotkey import GlobalHotkey
        if self.hotkey:
            self.hotkey.stop()
            self.hotkey = None
        combo = combo if combo is not None else self.vcfg.get("ptt_hotkey", "ctrl+alt+o")
        if not combo:
            return False
        try:
            self.hotkey = GlobalHotkey(combo, self.push_to_talk)
        except ValueError as e:
            self.bus.notify(f"Bad push-to-talk hotkey: {e}")
            return False
        return self.hotkey.start()

    def load_wake(self) -> None:
        """Load (or reload) the custom wake word model. Missing model -> push-to-talk only."""
        from owen.voice.wakeword import WakeWord, resolve_model
        v = self.vcfg
        path = resolve_model(v.get("wake_model", "models/hey_owen.onnx"), ROOT)
        if path is None:
            self.wake = None
            log.warning("wake model %s not found - use push-to-talk (%s). See docs/wake-word.md",
                        v.get("wake_model"), v.get("ptt_hotkey", "ctrl+alt+o"))
            return
        self.wake = WakeWord(path, v.get("wake_threshold", 0.5))

    async def _load_voice(self) -> None:
        from owen.voice.audio import Mic
        from owen.voice.stt import STT, SoonSTT
        from owen.voice.tts import TTS
        v = self.vcfg
        self.tts = TTS(v.get("tts_voice", "en-GB-RyanNeural"), v.get("tts_rate", "+0%"),
                       v.get("output_device"), on_level=self.bus.level, store=DATA / "voice")
        if v.get("duck_media", True):
            from owen.voice.duck import Duck
            self.duck = Duck(float(v.get("duck_level", 0.2)), DATA / "ducked.json")
            self.duck.recover()              # sound left low by an Owen that stopped mid-sentence goes back up
        self.mic = Mic(v.get("input_device"))
        self.mic.start()
        if v.get("remove_own_sound", True):
            try:
                from owen.voice.loopback import Cleaner, Loopback
                self._loopback = Loopback()
                self.mic.cleaner = Cleaner(self._loopback.played).clean
                self._loopback.start()
            except Exception:  # noqa: BLE001 - a nicety
                log.exception("the laptop's own sound stays in the microphone")

        def failed(e: Exception) -> None:
            self.bus.set(State.ERROR)
            self.bus.notify(f"My speech model failed to load: {e}")
        # the biggest part of the start: he greets and listens meanwhile
        self.stt = SoonSTT(lambda: STT(v.get("stt_model", "small.en"), v.get("stt_device", "auto"),
                                       int(v.get("stt_beam_size", 5)), v.get("stt_vocabulary")), failed)
        await asyncio.to_thread(self.load_wake)

    def _track_level(self, shown: float) -> None:
        self._peak = max(getattr(self, "_peak", 0.0), shown / 6)  # undo the overlay's x6 scaling

    def _report_level(self) -> None:
        """Every 30 s log the loudest mic level, so a too-quiet or wrong mic shows up in the log."""
        now = time.monotonic()
        if now - getattr(self, "_peak_t", 0.0) < 30:
            return
        peak, self._peak, self._peak_t = getattr(self, "_peak", 0.0), 0.0, now
        need = self.vcfg.get("min_speech_rms", 0.01)
        log.info("mic peak level %.3f (speech starts at %.3f)%s", peak, need,
                 " - mic too quiet or wrong input_device?" if peak < need else "")

    def _wake_over_media(self) -> str | None:
        """Something is playing: look for the name in it, pause it, and return the command ('' = only the name).
        None when the sound ended or we should look elsewhere."""
        from owen.voice.over_media import after_name, wait_for_name
        audio = wait_for_name(
            self.mic, self.stt, found=self.hush.quiet, still_on=lambda: bool(_player.playing()), on_level=self._track_level,
            min_rms=self.vcfg.get("min_speech_rms", 0.01),
            cancel=lambda: self.ptt.is_set() or self.stopping.is_set() or self.mic_muted.is_set() or self.attention.is_set())
        if audio is None:
            return None
        text = self.stt.transcribe(audio)
        if after_name(text) and self.loop:
            try:
                better = asyncio.run_coroutine_threadsafe(self._understand(audio, text), self.loop).result(timeout=6)
                text = better if after_name(better) is not None else text
            except Exception as e:  # noqa: BLE001
                log.info("using the laptop's text: %s", type(e).__name__)
        log.info("heard over the sound: %r", text)
        said = after_name(text)
        if said is None and not self._drop_echo(self.stt.quick(audio[-int(1.6 * 16000):])):
            self.hush.back()                     # nobody went on talking: it was the video after all
            return None
        return said or ""

    def _spoken_wake(self) -> str | None:
        """Blocking fallback when there is no wake model: Whisper listens for 'Owen ...'.
        Returns the words after the wake phrase ('' = just woken), or None when stopping."""
        from owen.voice.stt import record_utterance
        v = self.vcfg
        while not self.stopping.is_set():
            if self.ptt.is_set():
                self.ptt.clear()
                return ""
            if self.attention.is_set():
                return ""
            if self.mic_muted.is_set():
                self.mic.read(timeout=0.2)
                continue
            if self.hush.enabled and _player.playing():
                command = self._wake_over_media()
                if command is not None:
                    return command
                continue
            audio = record_utterance(
                self.mic, silence_s=0.8, max_s=8, start_timeout_s=5, min_rms=v.get("min_speech_rms", 0.01),
                on_level=self._track_level, give_way=self.attention.is_set,
                cancel=lambda: self.ptt.is_set() or self.stopping.is_set() or self.mic_muted.is_set())
            self._report_level()
            if audio is None:
                continue
            text = self._drop_echo(self.stt.transcribe(audio))
            if not text:
                continue
            # Only speech that is (or, just after talking, may be) for Owen leaves the laptop.
            recent = time.monotonic() - self.last_talk_end < float(v.get("attentive_seconds", 90))
            if self.loop and (recent or split_wake(text) is not None or looks_like_command(text, self.router)):
                try:
                    text = asyncio.run_coroutine_threadsafe(
                        self._understand(audio, text), self.loop).result(timeout=6) or text
                except Exception as e:  # noqa: BLE001
                    log.info("using the laptop's text: %s", type(e).__name__)
            rest = split_wake(text)
            why = "said 'Owen'"
            plain = strip_greeting(text)
            if rest is None and plain:
                attentive = time.monotonic() - self.last_talk_end < float(v.get("attentive_seconds", 90))
                if v.get("idle_commands", True) and (self.router.match(plain) or self._routine(plain)):
                    rest, why = plain, "clear command"   # "open YouTube" works even without the name
                elif attentive and looks_like_command(plain):
                    rest, why = plain, "sounds like a command, we just talked"
                elif v.get("smart_follow_up", True) and (attentive or may_be_for_me(plain)) and self._meant_for_me(plain):
                    rest, why = plain, "follows from what we just did" if attentive else "it was meant for me"
            if text:
                log.info("idle heard: %r -> %s", text,
                         f"accepted ({why})" if rest is not None else "ignored (no 'Owen', not a command)")
            if rest is not None:
                return rest
        return None

    def _meant_for_me(self, text: str) -> bool:
        """Shortly after a conversation: ask a small model if this continues it ("now seek Cambodia")
        or is a video / other people talking. Runs on the listening thread; any problem means no."""
        if not self.loop or len(re.findall(r"\w+", text)) < 2:
            return False
        try:
            return asyncio.run_coroutine_threadsafe(self._judge(text), self.loop).result(timeout=6)
        except Exception as e:  # noqa: BLE001
            log.info("follow-up check skipped: %s", type(e).__name__)
            return False

    async def _judge(self, text: str, other: str = "") -> bool:
        """Runs on the main loop: the memory database lives there."""
        talk = "\n".join(f"{t['role']}: {t['content'][:300]}" for t in self.memory.recent_turns(limit=4, max_age_hours=1))
        two = f"\nA second listener understood: {other}" if other else ""
        return text_of(await self.llm.chat("control", [
            {"role": "system", "content": (
                "A laptop voice assistant overheard a sentence, without its name being said. Decide if the user "
                "is telling the ASSISTANT to do or answer something a laptop assistant can do, or if it is a video, a song or people "
                "talking to each other. Words may be mis-heard; a sentence that makes no sense is not for the assistant. "
                "Reply only YES or NO; if unsure, NO.")},
            {"role": "user", "content": f"Last conversation:\n{talk or '(none)'}\n\nOverheard: {text}{two}"}],
            essential=False)).strip().upper().startswith("YES")

    async def _nonsense(self, text: str) -> bool:
        """The laptop and the cloud heard completely different things: most likely it wasn't said to him at all
        (2026-12-18: talk in the room became "click a, open a, your mouse click", and he clicked)."""
        other = getattr(getattr(self, "agent", None), "also_heard", "")
        from owen.voice.ears import nothing_in_common
        if not other or split_wake(text) is not None or split_wake(other) is not None or not nothing_in_common(text, other):
            return False
        try:
            return not await asyncio.wait_for(self._judge(text, other), 3)
        except Exception as e:  # noqa: BLE001
            log.info("check skipped: %s", type(e).__name__)
            return False

    async def _answer_call(self, called: bool) -> None:
        """You only said his name: he answers like a person ("Yes?"). A soft sound when that would take longer."""
        from owen.voice.audio import beep
        word = phrases.pick("called") if called and self.vcfg.get("spoken_ack", True) else ""
        if word and self.tts and self.tts.has(word):
            await self.say(word)
        else:
            await asyncio.to_thread(beep, "wake", self.vcfg.get("output_device"))

    # ---------- more than one thing at a time ----------
    async def _finished_soon(self, req: Request) -> bool:
        """Wait for a request, but not longer than a few quiet seconds. False = let it go on in the background."""
        limit, since = float(self.vcfg.get("background_after_seconds", 4)), time.monotonic()
        while True:
            done, _ = await asyncio.wait({req.work}, timeout=0.2)
            if done:
                return True
            if req.busy or self._speech.locked():          # asking or telling something: that time doesn't count
                since = time.monotonic()
            elif limit > 0 and time.monotonic() - since > limit:
                return False

    def _to_background(self, req: Request) -> None:
        req.detached = True
        job = self.jobs.adopt(req.text[:70], req.work)
        self._jobs_open.append(req)
        self.memory.add_turn("assistant", "I'm working on that in the background and will tell you when it's done.")
        log.info("goes on in the background (task %d): %s", job.id, req.text[:80])
        req.work.add_done_callback(lambda _: self._has_news(req))

    def _has_news(self, req: Request) -> None:
        if req in self._jobs_open:
            self._jobs_open.remove(req)
        if req.work.cancelled() or self.stopping.is_set():
            return
        if req.work.exception():
            log.error("background request failed", exc_info=req.work.exception())
            reply = phrases.pick("failed")
        else:
            reply = str(req.work.result() or "")
        if decides_sound(req.tools):
            self.hush.forget()
        log.info("background result (%.0f s): %s", time.monotonic() - req.started, reply[:200])
        print(f"owen> {reply}")
        self.bus.notify(reply[:200])
        if reply and not quiet_ack(req.text, reply, req.tools, set(self.vcfg.get("silent_tools") or SILENT_TOOLS)):
            self._news.append((reply, req))
            self.attention.set()

    async def _tell_news(self) -> str:
        """Say what came in from the background: first its questions, then one result. Returns what was said."""
        said = ""
        while self._asks:
            summary, answer = self._asks.pop(0)
            if not answer.done():                # cancelled meanwhile
                yes = await self._ask(summary)
                if not answer.done():
                    answer.set_result(yes)
        while self._news:
            said, req = self._news.pop(0)
            if req is not self._latest and said.rstrip().endswith("?"):
                # its question came after they had moved on: asking it now would only interrupt (it stays in the
                # notification, and the task can be picked up again by asking)
                log.info("stale question from the background, not asked: %s", said[:120])
                said = ""
                continue
            if req is not self._latest:          # they asked other things since: say that this is the earlier one
                said = f"{phrases.pick('back_to')} {said}"
            await self.say(said)
            break
        if not self._news and not self._asks:
            self.attention.clear()
        return said

    def _still_on(self, text: str) -> Request | None:
        """A background request that says the same as `text` and is still running (a sentence heard twice, or said
        again while waiting). Short commands ('next', 'louder') are meant to repeat."""
        from owen.voice.ears import same_words
        if len(text.split()) < 4:
            return None
        return next((r for r in self._jobs_open if r.work is not None and not r.work.done()
                     and same_words(r.text, text)), None)

    def _stop_background(self) -> bool:
        """"Stop" with nothing else going on ends the job started last."""
        if not self._jobs_open:
            return False
        req = self._jobs_open.pop()
        req.work.cancel()
        log.info("stopped in the background: %s", req.text[:80])
        return True

    def _patience(self, reply: str, did_something: bool = True) -> float:
        """How long to keep listening after a reply: longer when he asked something or you two are just talking."""
        short = float(self.vcfg.get("follow_up_seconds", 8))
        talking = reply.rstrip().endswith("?") or not did_something
        return max(short, float(self.vcfg.get("chat_follow_up_seconds", 14))) if short > 0 and talking and not self.hush.paused else short

    async def conversation(self, first: str = "", called: bool = False, news: bool = False) -> None:
        """One wake: listen, answer, then keep listening for follow-ups without the wake word.
        `first` is a command already spoken together with the wake phrase; `called` = only the name was said;
        `news` = nobody spoke, a background job has something to tell or ask."""
        from owen.voice.audio import beep
        from owen.voice.interrupt import is_stop
        v = self.vcfg
        if not first and not news:
            await self._answer_call(called)
        if not self.interrupted:                 # else your first words are waiting in there
            self.mic.clear()
        self.interrupted = False
        timeout = v.get("start_timeout_seconds", 5)
        media_on = False          # media just started: only act on command-like speech
        deadline = 0.0
        while not self.stopping.is_set():
            if self.attention.is_set() and not first:
                timeout = self._patience(await self._tell_news())
                media_on = False
            if first:
                text, first = first, ""
                self._turn = None                # heard together with the wake word: not timed
                self.bus.set(State.THINKING)
            else:
                if media_on:
                    timeout = max(0.0, deadline - time.monotonic())
                    if timeout < 0.5:
                        text = ""
                    else:
                        text = await self.listen(start_timeout=timeout)
                else:
                    text = await self.listen(start_timeout=timeout)
            if not text and self.interrupted:    # you cut him off but the words were lost: keep listening
                self.interrupted = False
                continue
            if not text and self.attention.is_set():
                continue
            if text and is_stop(text) and not self.interrupted and self._stop_background():
                await self.say(phrases.pick("stopped"))
                continue
            if text and is_stop(text) and self.interrupted:
                log.info("quiet now: %r", text)  # nothing to answer, just listen
                self.interrupted = False
                timeout = v.get("follow_up_seconds", 8)
                continue
            self.interrupted = False
            if not text:
                log.info("no speech heard - going idle (say \"Owen, ...\" or press push-to-talk)")
                break
            if media_on and not looks_like_command(text, self.router):
                log.info("follow-up ignored (sounds like the video, not you): %r", text)
                continue
            if await self._nonsense(text):
                log.info("ignored (two ears heard different things): %r / %r", text, self.agent.also_heard)
                self.agent.also_heard = ""
                timeout = v.get("follow_up_seconds", 8)
                continue
            log.info("heard: %s", text)
            if words := getattr(self.bus, "words", None):
                words(text)                      # the cleaned-up version replaces the live words
            turn = getattr(self, "_turn", None)
            turn = turn if turn and not turn.done else None
            if turn:
                turn.mark("heard")
            rest = split_wake(text)
            if rest:
                text = rest
            if (same := self._still_on(text)) is not None:
                # the same request again while it is still running: don't start it twice, don't ask the brain
                log.info("asked again while still on it (%.0f s in): %r", time.monotonic() - same.started, text)
                await self.say(phrases.pick("already_on"))
                timeout = v.get("follow_up_seconds", 8)
                continue
            req = self._latest = Request(text)

            async def work(req: Request = req) -> str:
                CURRENT.set(req)                 # this request's own list of tools, also in everything it starts
                try:
                    return await self.handle(req.text)
                finally:
                    log_spend(req)
            self._work = req.work = asyncio.create_task(work())
            done = threading.Event()
            ear = asyncio.create_task(asyncio.to_thread(self._hear_stop, done)) if v.get("barge_in", True) else None
            try:
                if not await self._finished_soon(req):
                    if turn:
                        turn.mark("answer")
                    self._to_background(req)
                    self._work = None
                    done.set()
                    if not req.said:
                        await self.say(phrases.pick("working"))
                    if ear:
                        await ear
                    timeout = v.get("follow_up_seconds", 8)
                    media_on = starts_media(req.tools) and not self.interrupted
                    deadline = time.monotonic() + timeout
                    continue
                reply = await self._work
                if turn:
                    turn.mark("answer")
            except asyncio.CancelledError:
                if not req.work.cancelled() or self.stopping.is_set():
                    raise
                done.set()
                log.info("stopped by the user")
                timeout = v.get("start_timeout_seconds", 5)
                continue
            finally:
                done.set()
            if decides_sound(req.tools):
                self.hush.forget()
            silent = set(v.get("silent_tools") or SILENT_TOOLS)
            again = False
            if v.get("silent_actions", True) and quiet_ack(text, reply, req.tools, silent):
                print(f"owen> {reply}  (chime only)")
                log.info("owen (quiet): %s", reply)
                self._timed("voice")             # the chime starts now
                await asyncio.to_thread(beep, "done", v.get("output_device"))
                again = await asyncio.to_thread(self.hush.back)      # a quick command: the music goes right on
                self.bus.set(State.IDLE)
            else:
                await self.say(reply)
            if ear:
                await ear                        # it must not take the first words of the next command
            timeout = self._patience(reply, bool(req.tools))
            if timeout <= 0:
                break
            media_on = (again or starts_media(req.tools)) and not self.interrupted
            deadline = time.monotonic() + timeout

    async def run_voice(self) -> None:
        from owen.voice.audio import beep
        self.loop = asyncio.get_running_loop()
        self._start_background()
        self.voice_mode = True
        self.bus.set(State.THINKING)
        try:
            await self._load_voice()
        except Exception as e:  # noqa: BLE001
            log.exception("voice start-up failed")
            self.bus.set(State.ERROR)
            self.bus.notify(f"Voice failed to start: {e}")
            return
        self.bus.set(State.IDLE)
        self.start_hotkey()
        hello = ""
        if self.cfg.get("assistant", {}).get("greet_on_start", True):
            hello = await self._hello()
            await self.say(hello)
            self.bus.set(State.IDLE)
        ready = asyncio.create_task(self._get_ready(hello))  # noqa: F841 - keeps it alive
        if self.wake is None:
            self.bus.notify("No wake word model yet - say \"Owen, ...\" or press "
                            f"{self.vcfg.get('ptt_hotkey', 'ctrl+alt+o')} to talk.")
        log.info("listening for wake word / push-to-talk")
        just_started = True  # right after the greeting, listen straight away - no wake word needed
        slips: list[float] = []
        try:
            while not self.stopping.is_set():
                first, called = "", False
                try:                              # one bad moment while waiting must not leave Owen deaf
                    if just_started and not self.attention.is_set():
                        just_started = False
                    elif self.wake is None and self.vcfg.get("spoken_wake_fallback", True):
                        got = await asyncio.to_thread(self._spoken_wake)
                        if got is None:
                            break
                        first, called = got, got == ""
                    elif not await asyncio.to_thread(self._wait_for_wake):
                        break
                except Exception:  # noqa: BLE001
                    log.exception("waiting to be called failed; listening again")
                    now = time.monotonic()
                    slips = [t for t in slips if now - t < 600] + [now]
                    if len(slips) > 8:
                        self.bus.set(State.ERROR)
                        self.bus.notify("Listening keeps failing; please restart Owen.")
                        break
                    self.mic.clear()
                    await asyncio.sleep(2)
                    continue
                news = not first and self.attention.is_set()
                try:
                    await asyncio.to_thread(self.hush.quiet)      # the hotkey, a wake word or news got us here
                    for r in self._jobs_open:
                        if decides_sound(r.tools):                # music a job is starting right now stays
                            self.hush.forget()
                    await self.conversation(first, called, news)
                    self.last_talk_end = time.monotonic()
                except Exception:  # noqa: BLE001
                    log.exception("conversation failed")
                    self.bus.set(State.ERROR)
                    await asyncio.to_thread(beep, "error", self.vcfg.get("output_device"))
                    await asyncio.sleep(1.5)
                await asyncio.to_thread(self.hush.back)
                self.bus.set(State.IDLE)
                if self.wake:
                    self.wake.reset()
                self.ptt.clear()
                self.mic.clear()
        finally:
            if self.hotkey:
                self.hotkey.stop()
            self.mic.stop()
            if loop := getattr(self, "_loopback", None):
                loop.stop()
            self.memory.close()
