"""Many at once: a task hands independent parts to helpers that run at the same time, each with its own browser tab."""
from __future__ import annotations

import asyncio
import json
import time

from owen.skills import _worker, browser
from owen.skills.base import ToolRegistry, tool
from tests.conftest import call, reply


class RoutedLLM:
    """Answers each worker by its goal (they talk to the model at the same time, so order can't be scripted)."""

    def __init__(self, script: dict[str, list[dict]]) -> None:
        self.script, self.calls = {k: list(v) for k, v in script.items()}, []

    async def chat(self, route, messages, tools=None, **kw):
        from owen.llm.client import ChatResult
        self.calls.append(route)
        if route == "check":
            return ChatResult(reply('{"done": true, "missing": ""}'), "fake", 0.0)
        goal = messages[0]["content"]
        key = next(k for k in self.script if k in goal)
        return ChatResult(self.script[key].pop(0), "fake", 0.0)


def finish(answer: str, keep: list | None = None) -> dict:
    return call("finish", {"answer": answer, "complete": True, "keep": keep or []})


def three_laptops(monkeypatch, gb: float):
    monkeypatch.setattr(_worker, "_windows", lambda: [])
    monkeypatch.setattr(_worker, "_tabs", lambda: {})
    monkeypatch.setattr(_worker, "free_gb", lambda: gb)
    monkeypatch.setattr(_worker, "SETTLE_S", 0.01)
    running, most, tabs = [0], [0], []
    reg = ToolRegistry()

    @tool("look_up", "Look up", {"question": {"type": "string"}})
    async def look_up(question: str) -> str:
        running[0] += 1
        most[0] = max(most[0], running[0])
        tabs.append(browser.OWNER.get())
        await asyncio.sleep(0.2)
        running[0] -= 1
        return f"{question}: 42"
    reg.add(look_up)
    llm = RoutedLLM({
        "Compare three laptops": [
            call("work_in_parallel", {"parts": [{"goal": "Find the price of laptop A"}, {"goal": "Find the price of laptop B"},
                                                {"goal": "Find the price of laptop C"}]}),
            finish("A, B and C all cost 42.")],
        "laptop A": [call("look_up", {"question": "A"}), finish("A costs 42.", keep=["A page"])],
        "laptop B": [call("look_up", {"question": "B"}), finish("B costs 42.")],
        "laptop C": [call("look_up", {"question": "C"}), finish("C costs 42.")]})
    w = _worker.Worker({"llm": llm, "tools": reg, "cfg": {}}, "Compare three laptops", know=lambda g: "")
    w.busy = running                              # for the memory test: helpers working right now
    return w, most, tabs


async def test_helpers_work_at_the_same_time(monkeypatch) -> None:
    w, most, tabs = three_laptops(monkeypatch, gb=8.0)
    t = time.monotonic()
    out = await w.run()
    assert out == "A, B and C all cost 42."
    assert most[0] == 3 and time.monotonic() - t < 0.5            # all three at once, not one after another
    assert len(set(tabs)) == 3 and "" not in tabs and browser.OWNER.get() == ""     # a tab each, none of the conversation's
    sent = json.dumps([m for m in w.messages if m["role"] == "tool"])
    assert "Part 1 (Find the price of laptop A): A costs 42." in sent and "it kept open: A page" in sent


async def test_little_free_memory_means_helpers_take_turns(monkeypatch) -> None:
    w, most, _ = three_laptops(monkeypatch, gb=2.0)               # 2 GB free: one at a time, but all parts get done
    assert await w.run() == "A, B and C all cost 42." and most[0] == 1


async def test_memory_is_read_before_each_start(monkeypatch) -> None:
    """Free memory falls as helpers start; the third waits until one ends and gives memory back."""
    w, most, _ = three_laptops(monkeypatch, gb=0)
    monkeypatch.setattr(_worker, "SETTLE_S", 0.05)                # a started helper is at work before the next reading
    monkeypatch.setattr(_worker, "room_for_helper", lambda: w.busy[0] < 2)     # memory for two busy helpers only
    assert await w.run() == "A, B and C all cost 42." and most[0] == 2


async def test_helpers_dont_hire_helpers_or_tidy(monkeypatch) -> None:
    monkeypatch.setattr(_worker, "_windows", lambda: [])
    tidied: list = []
    monkeypatch.setattr(_worker.Worker, "_tidy", lambda self, keep: tidied.append(self.goal))
    llm = RoutedLLM({"Big job": [call("work_in_parallel", {"parts": ["Small job"]}), finish("All done.")],
                     "Small job": [call("work_in_parallel", {"parts": ["Tiny job"]}), finish("Small done.")]})
    w = _worker.Worker({"llm": llm, "tools": ToolRegistry(), "cfg": {}}, "Big job", know=lambda g: "")
    assert await w.run() == "All done."
    assert tidied == ["Big job"]                                   # only the main task cleans up


class FakePage:
    def __init__(self) -> None:
        self.closed = False

    def is_closed(self) -> bool:
        return self.closed

    def on(self, event, fn) -> None:
        pass


class FakeCtx:
    def __init__(self) -> None:
        self.pages: list = []

    async def new_page(self) -> FakePage:
        p = FakePage()
        self.pages.append(p)
        return p


async def test_each_job_browses_in_its_own_tab() -> None:
    b = browser.Browser()
    b._ctx = FakeCtx()
    mine = await b.page()

    async def as_job(name: str) -> FakePage:
        browser.OWNER.set(name)
        return await b.page()
    one, two, one_again = await asyncio.gather(as_job("task-1"), as_job("task-2"), as_job("task-1"))
    assert one is one_again and len({id(mine), id(one), id(two)}) == 3
    assert await b.page() is mine                                  # the conversation keeps its own tab
