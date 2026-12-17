"""Multi-step planner: plan parsing, step-by-step execution, stops, safety, background."""
from __future__ import annotations

from tests.conftest import FakeLLM, call, reply

from owen.core.safety import Safety
from owen.skills import planner
from owen.skills.base import ToolRegistry, tool

CFG = {"assistant": {"name": "Owen", "user_title": "sir"}, "agent": {"max_tool_steps": 5}}


def _tools(seen: list) -> ToolRegistry:
    reg = ToolRegistry()

    @tool("open_app", "Open an app", {"name": {"type": "string"}})
    def open_app(name: str) -> str:
        seen.append(("open_app", name))
        return f"Opened {name}."

    @tool("send_message", "Send a message", {"text": {"type": "string"}}, safety=Safety.CONFIRM)
    def send_message(text: str) -> str:
        seen.append(("send_message", text))
        return "Sent."

    @tool("computer_task", "nested", {})
    def computer_task() -> str:
        return "no"

    for t in (open_app, send_message, computer_task):
        reg.add(t)
    return reg


def _ctx(llm, seen, confirm=None, jobs=None, said=None) -> dict:
    reg = _tools(seen)

    async def notify(text: str) -> None:
        (said if said is not None else []).append(text)

    ctx = {"llm": llm, "cfg": CFG, "tools": reg, "confirm": confirm, "notify": notify, "jobs": jobs}
    reg.add(planner.setup(ctx)[0])
    return ctx


def test_parse_plan_fenced_garbage_and_cap():
    assert planner.parse_plan('```json\n["Open Notepad", "Type hi"]\n```', "g") == ["Open Notepad", "Type hi"]
    assert planner.parse_plan("sure, I'll just do it", "the goal") == ["the goal"]
    assert planner.parse_plan('["", "  "]', "g") == ["g"]
    assert len(planner.parse_plan(str([f"s{i}" for i in range(10)]).replace("'", '"'), "g")) == 6


async def test_steps_run_in_order(actions):
    seen: list = []
    said: list = []
    llm = FakeLLM(reply('["Open Notepad", "Open Calculator"]'),
                  call("open_app", {"name": "notepad"}), reply("Notepad is open."),
                  call("open_app", {"name": "calc"}), reply("Calculator is open."))
    out = await _ctx(llm, seen, said=said)["tools"].get("plan_task").run({"goal": "open notepad then calc"})
    assert seen == [("open_app", "notepad"), ("open_app", "calc")]
    assert out == "Calculator is open."
    assert said and said[0].startswith("Plan: 1) Open Notepad.")
    # step 2's prompt carries what step 1 did
    step2_system = llm.calls[3][1][0]["content"]
    assert "1. Open Notepad -> Notepad is open." in step2_system
    assert "CURRENT STEP (2 of 2)" in step2_system


async def test_sub_registry_excludes_nesting_tools(actions):
    llm = FakeLLM(reply('["Do it"]'), reply("Done it."))
    await _ctx(llm, [])["tools"].get("plan_task").run({"goal": "x"})
    names = {s["function"]["name"] for s in llm.calls[1][2]}
    assert "open_app" in names and "send_message" in names
    assert not names & {"plan_task", "escalate"}
    assert "computer_task" in names          # steps can work on the screen


async def test_stuck_step_stops_plan(actions):
    seen: list = []
    llm = FakeLLM(reply('["Open Foo", "Open Bar"]'), reply("I'm stuck at finding Foo."))
    out = await _ctx(llm, seen)["tools"].get("plan_task").run({"goal": "foo then bar"})
    assert out.startswith("I'm stuck at step 1, Open Foo.")
    assert len(llm.calls) == 2  # step 2 never ran


async def test_question_stops_plan(actions):
    llm = FakeLLM(reply('["Open chat", "Send hi"]'), reply("QUESTION: Which chat, Dana or Sam?"))
    out = await _ctx(llm, [])["tools"].get("plan_task").run({"goal": "message hi"})
    assert out == "Before step 1, Open chat: Which chat, Dana or Sam?"


async def test_declined_confirm_stops_and_sends_nothing(actions):
    seen: list = []

    async def deny(summary: str) -> bool:
        return False

    llm = FakeLLM(reply('["Send hi", "Open notes"]'),
                  call("send_message", {"text": "hi"}), reply("Okay, I didn't send it."))
    out = await _ctx(llm, seen, confirm=deny)["tools"].get("plan_task").run({"goal": "send hi then notes"})
    assert seen == []
    assert "didn't confirm step 1" in out
    assert len(llm.calls) == 3


async def test_background_returns_task_id(actions):
    class Jobs:
        def __init__(self):
            self.started = []

        def start(self, title, factory):
            self.started.append((title, factory))

            class J:
                id = 7
            return J()

    jobs = Jobs()
    out = await _ctx(FakeLLM(), [], jobs=jobs)["tools"].get("plan_task").run(
        {"goal": "long thing", "background": True})
    assert "task 7" in out
    assert jobs.started[0][0] == "Plan: long thing"
