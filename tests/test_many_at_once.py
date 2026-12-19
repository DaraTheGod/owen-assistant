"""Several things at once: long work goes to the background, reports back, asks at a quiet moment, can be stopped."""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace as N

from owen.core import phrases
from owen.core.app import Owen
from owen.core.events import EventBus
from owen.core.request import CURRENT, Request, in_background
from owen.core.state import State
from owen.core.tasks import TaskManager
from owen.llm.agent import Agent
from owen.llm.router import Router
from owen.skills import _operator, _walk, documents, planner, search
from owen.skills._operator import Control
from owen.skills.base import ToolRegistry, tool
from tests.conftest import FakeLLM, call, reply
from tests.test_operator import BUTTON, FakeHands, Screen, finish, op, view


# ---------------------------------------------------------------- the conversation
def owen(memory, says: list[str], work, monkeypatch, **voice) -> Owen:
    """An Owen without microphone: `says` are the user's sentences, `work(text)` does what is asked."""
    o = Owen.__new__(Owen)
    o.cfg = {"voice": {"background_after_seconds": 0.3, "barge_in": False, "follow_up_seconds": 8, **voice}}
    o.memory, o.router, o.jobs = memory, Router(), TaskManager(EventBus())
    o.bus = N(state=State.IDLE, set=lambda *a: None, level=lambda *a: None, notify=lambda *a: None)
    o.mic = N(clear=lambda: None, muted=threading.Event())
    o.hush = N(forget=lambda: None, back=lambda: False, quiet=lambda: None, paused=[])
    o.stopping, o.attention, o.interrupted, o._speech = threading.Event(), threading.Event(), False, asyncio.Lock()
    o._jobs_open, o._news, o._asks, o._work, o.voice_mode, o.spoken = [], [], [], None, True, []

    async def say(text, *a, **k):
        o.spoken.append(text)

    async def listen(start_timeout, state=State.LISTENING):
        for _ in range(40):                       # like the microphone: waiting gives way to news
            if says and (state == State.CONFIRMING or not says[0].startswith("(wait)")):
                return says.pop(0)
            if state == State.LISTENING and o.attention.is_set():
                if says and says[0].startswith("(wait)"):
                    says[0] = says[0][6:]
                return ""
            await asyncio.sleep(0.05)
        return ""

    o.say, o.listen, o.handle = say, listen, work
    monkeypatch.setattr("owen.voice.audio.beep", lambda *a, **k: None)
    return o


async def test_long_work_goes_on_while_you_keep_talking(memory, monkeypatch):
    async def work(text):
        if "news" in text:
            CURRENT.get().tools.append(("research", {}))
            await asyncio.sleep(1.0)
            assert in_background()
            return "Three big stories today."
        CURRENT.get().tools.append(("get_datetime", {}))
        return "It's noon."
    o = owen(memory, ["what time is it", "(wait)"], work, monkeypatch)
    await asyncio.wait_for(o.conversation("find some news"), 10)
    assert o.spoken[0] in phrases.POOLS["working"]
    assert o.spoken[1] == "It's noon." and o.spoken[2].endswith(" Three big stories today.")     # "back to your other ..."
    assert [j.status for j in o.jobs.list()] == ["done"] and not o._jobs_open and not o.attention.is_set()


async def test_quick_work_stays_in_front(memory, monkeypatch):
    async def work(text):
        return "Hello there."
    o = owen(memory, [], work, monkeypatch)
    await asyncio.wait_for(o.conversation("hi"), 10)
    assert o.spoken == ["Hello there."] and not o.jobs.list()


async def test_a_background_job_asks_before_it_sends_and_default_is_no(memory, monkeypatch):
    got = []

    async def work(text):
        await asyncio.sleep(0.8)
        got.append(await o.confirm("Send 'hi' to Dana."))
        return "Finished with that."
    for answer, want in (("yes", True), ("", False)):
        got.clear()
        o = owen(memory, [answer] if answer else [], work, monkeypatch)

        async def quiet(start_timeout, state=State.LISTENING, o=o, real=o.listen, answer=answer):
            if state == State.CONFIRMING:
                return answer
            for _ in range(60):
                if o.attention.is_set():
                    break
                await asyncio.sleep(0.05)
            return ""
        o.listen = quiet
        await asyncio.wait_for(o.conversation("send hi to Dana and tidy up"), 20)
        asked = [s for s in o.spoken if "Send 'hi' to Dana." in s]
        assert asked and "About 'send hi to Dana and tidy up'" in asked[0] and got == [want]
        assert o.spoken[-1] == "Finished with that."


async def test_stop_ends_the_background_job(memory, monkeypatch):
    async def work(text):
        await asyncio.sleep(30)
    o = owen(memory, ["stop"], work, monkeypatch)
    await asyncio.wait_for(o.conversation("write a long report"), 10)
    await asyncio.sleep(0.05)
    assert o.jobs.list()[0].status == "cancelled" and not o._jobs_open and o.spoken[1] in phrases.POOLS["stopped"]


async def test_a_job_that_breaks_says_so(memory, monkeypatch):
    async def work(text):
        await asyncio.sleep(0.7)
        raise RuntimeError("secret detail")
    o = owen(memory, ["(wait)"], work, monkeypatch)
    await asyncio.wait_for(o.conversation("do the thing"), 10)
    assert o.spoken[1] in phrases.POOLS["failed"] and "secret" not in " ".join(o.spoken)


async def test_a_background_notice_is_not_spoken_over_the_user(memory, monkeypatch):
    o = owen(memory, [], None, monkeypatch)
    CURRENT.set(Request("x", detached=True))
    await o.notify("Closing Notepad.")
    assert o.spoken == []
    CURRENT.set(Request("x"))
    await o.notify("Closing Notepad.")
    assert o.spoken == ["Closing Notepad."]


async def test_the_same_request_again_is_not_started_twice(memory, monkeypatch):
    """2026-12-19: the owner's sentence came back 15 s later and was answered again while the first was still running."""
    started = []

    async def work(text):
        started.append(text)
        await asyncio.sleep(1.2)
        return "Made it more detailed."
    again = "please look at what you just drew and make it more detailed with some colour"
    o = owen(memory, [again, "(wait)"], work, monkeypatch)
    await asyncio.wait_for(o.conversation(again), 10)
    assert started == [again]
    assert o.spoken[1] in phrases.POOLS["already_on"] and o.spoken[-1].endswith("Made it more detailed.")


async def test_short_commands_may_repeat(memory, monkeypatch):
    done = []

    async def work(text):
        done.append(text)
        return "Next song."
    o = owen(memory, ["next song"], work, monkeypatch)
    await asyncio.wait_for(o.conversation("next song"), 10)
    assert done == ["next song", "next song"]


async def test_a_question_after_you_moved_on_is_not_asked(memory, monkeypatch):
    o = owen(memory, [], None, monkeypatch)
    old, new = Request("open Finder"), Request("what time is it")
    o._latest = new
    o._news = [("I can't find Finder on this laptop. Did you mean File Explorer?", old), ("The report is ready.", old)]
    o.attention.set()
    said = await o._tell_news()
    assert o.spoken == [said] and said.endswith("The report is ready.") and not o.attention.is_set()


def test_the_cloud_copying_an_earlier_sentence_is_caught():
    from owen.voice.ears import copied
    earlier = "Hey Owen, please look at what you just draw, and it is not really good yet."
    situation = f"Window in front: Sketchpad\nUser said: {earlier}\nAssistant said: On it."
    assert copied("please look at what you just draw, and it is not really good yet.",
                  "The chat will be locked, you know.", situation)
    # really said again: the laptop heard it too
    assert not copied("please look at what you just draw, it is not good yet",
                      "please look what you just drew it is not good yet", situation)
    assert not copied("some news", "the chat", situation)                 # short: can't tell
    assert not copied("open the weather for tomorrow in Phnom Penh", "the chat will be locked", situation)


# ---------------------------------------------------------------- the brain
async def test_each_request_has_its_own_tools(memory, actions):
    reg = ToolRegistry()

    async def slow(n: int) -> str:
        await asyncio.sleep(0.05)
        return f"did {n}"
    reg.add(tool("slow", "x", {"n": {"type": "integer"}})(slow))

    async def ask(n: int) -> Request:
        req = Request(f"job {n}")
        CURRENT.set(req)
        await Agent(FakeLLM(call("slow", {"n": n}), reply("ok")), reg, memory, {}).respond(req.text)
        return req
    a, b = await asyncio.gather(asyncio.create_task(ask(1)), asyncio.create_task(ask(2)))
    assert a.tools == [("slow", {"n": 1})] and b.tools == [("slow", {"n": 2})]


async def test_he_knows_what_is_running(memory):
    llm = FakeLLM(reply("Still on it."))
    agent = Agent(llm, ToolRegistry(), memory, {})
    agent.jobs = TaskManager(EventBus())
    work = asyncio.create_task(asyncio.sleep(5))
    agent.jobs.adopt("compare laptops", work)
    await agent.respond("how is it going")
    assert "compare laptops" in str(llm.calls[0][1])
    work.cancel()


async def test_the_mouse_belongs_to_one_job(memory, actions):
    reg, ran = ToolRegistry(), []
    reg.add(tool("scroll", "x", {})(lambda: ran.append("scroll") or "ok"))
    reg.add(tool("open_app", "x", {})(lambda: ran.append("open") or "ok"))
    agent = Agent(FakeLLM(), reg, memory, {})
    async with _operator._lock:
        assert "another job" in await agent.direct("scroll", "scroll", {})
        waiting = asyncio.create_task(agent.direct("open it", "open_app", {}))
        await asyncio.sleep(0.05)
        assert ran == []
    await waiting
    assert ran == ["open"]


def test_an_addition_goes_to_the_task_it_belongs_to():
    import time
    flights, poster = N(goal="find cheap flights to Bangkok"), N(goal="make a poster for the school party")
    now = time.monotonic()
    ctx = {"tasks_open": [(poster, now - 5), (flights, now)]}
    assert planner._earlier(ctx, "the school poster") is poster
    assert planner._earlier(ctx, "something") is flights and planner._earlier(ctx, "x") is None


# ---------------------------------------------------------------- research you can watch
class Page:
    def __init__(self) -> None:
        self.url, self.seen, self.closed = "about:blank", [], False

    async def goto(self, url, **k):
        self.url = url
        self.seen.append(url)

    async def evaluate(self, js, arg):
        self.seen.append("point" if js is _walk.POINT else "scroll")
        return False

    async def inner_text(self, sel):
        return f"text of {self.url}"

    async def close(self):
        self.closed = True


async def test_the_window_searches_opens_scrolls_and_goes_back():
    page = Page()

    async def window():
        return page
    w = _walk.Walk(N(window=window), "cambodia news")
    w.start()
    w.add(["https://a.com/1", "https://b.com/2"])
    for _ in range(100):
        if len(w.texts) == 2:
            break
        await asyncio.sleep(0.02)
    await w.finish()
    home = _walk.SEARCH + "cambodia+news"
    assert page.seen == [home, "point", "https://a.com/1", "scroll", home, "point", "https://b.com/2", "scroll"] and page.closed


async def test_research_works_without_a_window_and_searches_again(monkeypatch):
    async def find(llm, q, n=8):
        return [(f"T {q}", f"https://x.com/{len(q)}", "words " * 60)]

    async def read_all(results, limit, timeout=8):
        return list(results)
    monkeypatch.setattr(search, "find", find)
    monkeypatch.setattr(search, "read_all", read_all)

    async def broken():
        raise RuntimeError
    w = _walk.Walk(N(window=broken), "t")
    w.start()
    llm = FakeLLM(reply("one\ntwo longer"), reply("SEARCH: better words here"), reply("Here it is."))
    assert await search.research(llm, "topic", walk=w) == "Here it is."
    await w.finish()
    assert len(llm.calls) == 3


def test_open_source_by_number_or_site(monkeypatch):
    opened: list = []
    monkeypatch.setattr(search.web, "open_in_chrome", opened.append)
    monkeypatch.setitem(documents.LAST, "links", [("Floods", "https://bbc.com/a"), ("Trade", "https://khmertimes.com/b")])
    search.open_source("the second one")
    search.open_source("the BBC article")
    assert opened == ["https://khmertimes.com/b", "https://bbc.com/a"]


# ---------------------------------------------------------------- play once
async def test_play_is_pressed_once(monkeypatch):
    real = asyncio.sleep
    monkeypatch.setattr(_operator.asyncio, "sleep", lambda s: real(0))
    top, bottom = Control(BUTTON, "Play", (10, 10, 50, 50)), Control(BUTTON, "Pause", (10, 700, 50, 740))
    hands = FakeHands()
    llm = FakeLLM(call("click", {"n": 1, "effect": "none"}), call("click", {"n": 2, "effect": "none"}), finish("It's playing."))
    o = op(llm, Screen(view(top, bottom)), hands, goal="play a song on Spotify")
    o.playing = lambda: "'Beginning' by Djo (Spotify)" if hands.log else ""
    assert "playing" in await o.run()
    assert sum(x[0] in ("click", "invoke") for x in hands.log) == 1
    assert "already playing" in str(llm.calls[2][1])


def test_links_are_opened_as_links(monkeypatch):
    from owen.skills import system
    opened, ran = [], []
    monkeypatch.setattr(system.os, "startfile", opened.append, raising=False)
    monkeypatch.setattr(system.subprocess, "Popen", lambda t, **k: ran.append(t))
    for t in ("spotify:search:djo", "ms-settings:display", "https://a.com", "whatsapp:"):
        system.launch(t)
    system.launch("code")
    assert len(opened) == 4 and ran == ["code"]


def test_an_app_that_starts_cold_is_asked_again(monkeypatch):
    from owen.skills import system, web
    seen, asked, front = iter([0, 0, 7, 7]), [], []
    monkeypatch.setattr(web, "app_window", lambda p: next(seen))
    monkeypatch.setattr(web.time, "sleep", lambda s: None)
    monkeypatch.setattr(web._win, "focus", front.append)
    monkeypatch.setattr(system, "launch", asked.append)
    assert web.bring_up("spotify.exe", "spotify:search:x") and asked == ["spotify:search:x"] and front == [7]
