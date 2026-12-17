"""do_task: plan, act with any tool, check the result, adapt, ask, stop on a no."""
from __future__ import annotations

import json

import pytest

from owen.core.safety import Safety
from owen.skills import _worker, planner
from owen.skills.base import ToolRegistry, tool
from tests.conftest import FakeLLM, call, reply

CFG = {"assistant": {"name": "Owen"}, "agent": {"max_tool_steps": 5}}
PLAN = call("set_plan", {"result": "A file with the answer exists", "say": "I'll write it down for you.",
                         "steps": [{"step": "Find it", "status": "doing"}, {"step": "Write it", "status": "todo"}]})
GOOD = reply('{"done": true, "missing": ""}')


def both(*calls: dict) -> dict:
    """Several tool calls in one answer."""
    return {"content": "", "tool_calls": [{**c["tool_calls"][0], "id": str(i)} for i, c in enumerate(calls)]}


def finish(answer: str, complete: bool = True) -> dict:
    return call("finish", {"answer": answer, "complete": complete})


@pytest.fixture(autouse=True)
def _no_laptop(monkeypatch):
    monkeypatch.setattr(_worker, "facts", lambda goal: "WHAT IS TRUE NOW\nInstalled: Word.")


def _ctx(llm, seen: list, confirm=None, jobs=None, said=None) -> dict:
    reg = ToolRegistry()

    @tool("look_up", "Look up", {"question": {"type": "string"}})
    def look_up(question: str) -> str:
        seen.append(("look_up", question))
        return "It is 42."

    @tool("write_file", "Write", {"path": {"type": "string"}, "content": {"type": "string"}}, safety=Safety.NOTIFY)
    def write_file(path: str, content: str) -> str:
        seen.append(("write_file", path))
        return f"Saved {path}."

    @tool("send_message", "Send", {"text": {"type": "string"}}, safety=Safety.CONFIRM)
    def send_message(text: str) -> str:
        seen.append(("send_message", text))
        return "Sent."

    async def notify(text: str) -> None:
        (said if said is not None else []).append(text)

    for t in (look_up, write_file, send_message):
        reg.add(t)
    ctx = {"llm": llm, "cfg": CFG, "tools": reg, "confirm": confirm, "notify": notify, "jobs": jobs}
    reg.add(planner.setup(ctx)[0])
    return ctx


async def _do(ctx: dict, **args) -> str:
    return await ctx["tools"].get("do_task").run(args)


async def test_a_goal_becomes_a_checked_result(actions) -> None:
    seen, said = [], []
    llm = FakeLLM(PLAN, call("look_up", {"question": "the answer"}), call("write_file", {"path": "a.txt", "content": "42"}),
                  finish("It's 42. I saved it in a.txt."), GOOD)
    result = await _do(_ctx(llm, seen, said=said), goal="find the answer and write it down")
    assert result == "It's 42. I saved it in a.txt."
    assert [s[0] for s in seen] == ["look_up", "write_file"]
    assert said == ["I'll write it down for you."]          # told once, not at every step
    route, messages, _ = llm.calls[-1]
    assert route == "check" and "Saved a.txt." in messages[1]["content"]    # judged on what the tools returned
    assert "Installed: Word." in llm.calls[0][1][0]["content"]              # knew the laptop before the first step


async def test_unfinished_work_goes_back_to_work(actions) -> None:
    seen: list = []
    llm = FakeLLM(PLAN, call("look_up", {"question": "the answer"}), finish("All done."),
                  reply('{"done": false, "missing": "The file was never written."}'),
                  call("write_file", {"path": "a.txt", "content": "42"}), finish("Saved in a.txt."), GOOD)
    assert await _do(_ctx(llm, seen), goal="find it and write it down") == "Saved in a.txt."
    assert ("write_file", "a.txt") in seen


async def test_an_honest_gap_is_reported(actions) -> None:
    llm = FakeLLM(PLAN, call("look_up", {"question": "x"}), finish("I found it but couldn't save the file.", complete=False))
    assert "couldn't save" in await _do(_ctx(llm, []), goal="x")


async def test_the_same_call_is_not_repeated_forever(actions) -> None:
    seen: list = []
    again = call("look_up", {"question": "x"})
    llm = FakeLLM(PLAN, again, again, again, again, finish("No luck.", complete=False))
    await _do(_ctx(llm, seen), goal="x")
    assert len(seen) == 3


async def test_a_question_is_asked_and_the_same_task_goes_on(actions) -> None:
    seen: list = []
    llm = FakeLLM(PLAN, call("ask_user", {"question": "Which project, shop or blog?"}),
                  call("write_file", {"path": "shop.txt", "content": "x"}), finish("Done in shop.txt."), GOOD)
    ctx = _ctx(llm, seen)
    assert await _do(ctx, goal="write the notes") == "Which project, shop or blog?"
    assert await _do(ctx, goal="write the notes", answer="the shop") == "Done in shop.txt."
    asked = json.dumps(llm.calls[2][1])
    assert "The owner answers: the shop" in asked and "Which project" in asked


async def test_a_no_ends_the_task(actions) -> None:
    async def deny(summary: str) -> bool:
        return False
    seen: list = []
    llm = FakeLLM(PLAN, both(call("send_message", {"text": "hi"}), call("write_file", {"path": "a.txt", "content": "x"})))
    result = await _do(_ctx(llm, seen, confirm=deny), goal="send hi and write it down")
    assert seen == [] and "stopped" in result


async def test_finish_waits_for_the_other_results(actions) -> None:
    seen: list = []
    llm = FakeLLM(PLAN, both(call("write_file", {"path": "a.txt", "content": "x"}), finish("Saved.")), finish("Saved a.txt."), GOOD)
    assert await _do(_ctx(llm, seen), goal="x") == "Saved a.txt."


async def test_it_cannot_start_itself(actions) -> None:
    llm = FakeLLM(finish("ok"))
    await _do(_ctx(llm, []), goal="x")
    names = {s["function"]["name"] for s in llm.calls[0][2]}
    assert {"set_plan", "ask_user", "finish", "look_up"} <= names and "do_task" not in names


async def test_background_returns_task_id(actions) -> None:
    class Jobs:
        def start(self, title, factory):
            self.title = title
            return type("J", (), {"id": 7})()
    jobs = Jobs()
    assert "task 7" in await _do(_ctx(FakeLLM(), [], jobs=jobs), goal="long thing", background=True)
    assert jobs.title == "long thing"


async def test_things_said_bit_by_bit_continue_the_same_task(actions) -> None:
    seen: list = []
    llm = FakeLLM(PLAN, call("write_file", {"path": "budget.xlsx", "content": "rent"}), finish("The budget is ready."), GOOD,
                  call("write_file", {"path": "budget.xlsx", "content": "rent, internet"}), finish("Added internet."), GOOD)
    ctx = _ctx(llm, seen)
    await _do(ctx, goal="make a budget")
    assert await _do(ctx, goal="make a budget", answer="also add internet, 20") == "Added internet."
    second = json.dumps(llm.calls[4][1])
    assert "also add internet, 20" in second and "Saved budget.xlsx." in second      # it still knows what it made
    assert "also add internet" in json.dumps(llm.calls[-1][1])                       # and the check knows it too


async def test_a_new_goal_starts_clean(actions) -> None:
    llm = FakeLLM(finish("One."), finish("Two."))
    ctx = _ctx(llm, [])
    await _do(ctx, goal="first thing")
    assert await _do(ctx, goal="second thing") == "Two."
    assert "first thing" not in json.dumps(llm.calls[1][1])
