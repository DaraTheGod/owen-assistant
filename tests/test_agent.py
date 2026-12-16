from __future__ import annotations

import pytest

from owen.core.safety import Safety
from owen.llm.agent import Agent, speakable
from owen.skills.base import Tool, ToolRegistry
from tests.conftest import FakeLLM, call, reply

CFG = {"assistant": {"name": "Owen", "user_title": "sir"}, "agent": {"max_tool_steps": 3}}


def make_tools(**safety: Safety) -> tuple[ToolRegistry, list]:
    ran: list[str] = []
    reg = ToolRegistry()
    for name, level in safety.items():
        reg.add(Tool(name, f"{name} tool", {"type": "object", "properties": {}},
                     lambda n=name: ran.append(n) or f"{n} ok", level,
                     describe=lambda a, n=name: f"Run {n}"))
    return reg, ran


async def test_plain_reply_is_stored(memory):
    agent = Agent(FakeLLM(reply("**All** well, sir. https://x.io")), ToolRegistry(), memory, CFG)
    out = await agent.respond("how's it going?")
    assert out == "All well, sir."
    assert [t["role"] for t in memory.recent_turns()] == ["user", "assistant"]


async def test_tool_call_then_answer(memory, actions):
    tools, ran = make_tools(get_time=Safety.AUTO)
    llm = FakeLLM(call("get_time"), reply("It's noon."))
    out = await Agent(llm, tools, memory, CFG).respond("time?")
    assert out == "It's noon." and ran == ["get_time"]
    tool_msg = llm.calls[1][1][-1]
    assert tool_msg["role"] == "tool" and tool_msg["content"] == "get_time ok"


async def test_escalate_switches_to_smart(memory):
    llm = FakeLLM(call("escalate", {"reason": "hard"}), reply("Deep answer."))
    out = await Agent(llm, ToolRegistry(), memory, CFG).respond("explain quantum")
    assert out == "Deep answer."
    assert [c[0] for c in llm.calls] == ["fast", "smart"]
    smart_tools = llm.calls[1][2] or []
    assert all(t["function"]["name"] != "escalate" for t in smart_tools)


async def test_confirm_declined_does_not_run(memory, actions):
    tools, ran = make_tools(delete_file=Safety.CONFIRM)
    asked: list[str] = []

    async def confirm(text: str) -> bool:
        asked.append(text)
        return False

    llm = FakeLLM(call("delete_file"), reply("Left it alone."))
    await Agent(llm, tools, memory, CFG, confirm=confirm).respond("delete it")
    assert ran == [] and asked == ["Run delete_file"]
    assert "NOT performed" in llm.calls[1][1][-1]["content"]
    assert actions[0][3] == "declined"


async def test_confirm_without_confirmer_is_refused(memory, actions):
    tools, ran = make_tools(send_email=Safety.CONFIRM)
    await Agent(FakeLLM(call("send_email"), reply("ok")), tools, memory, CFG).respond("send")
    assert ran == []


async def test_confirm_yes_runs(memory, actions):
    tools, ran = make_tools(shutdown=Safety.CONFIRM)

    async def confirm(text: str) -> bool:
        return True

    await Agent(FakeLLM(call("shutdown"), reply("Done.")), tools, memory, CFG,
                confirm=confirm).respond("shut down")
    assert ran == ["shutdown"] and actions[0][3] == "done"


async def test_notify_announces_then_runs(memory, actions):
    tools, ran = make_tools(open_app=Safety.NOTIFY)
    said: list[str] = []

    async def notify(text: str) -> None:
        said.append(text)

    await Agent(FakeLLM(call("open_app"), reply("Opened.")), tools, memory, CFG,
                notify=notify).respond("open notepad")
    assert said == ["Run open_app"] and ran == ["open_app"]


async def test_max_steps_stops(memory, actions):
    tools, _ = make_tools(loop=Safety.AUTO)
    llm = FakeLLM(*[call("loop") for _ in range(10)])
    out = await Agent(llm, tools, memory, CFG).respond("go")
    assert "more steps" in out and len(llm.calls) == 3


async def test_unknown_tool_and_bad_args(memory):
    tools, _ = make_tools(t=Safety.AUTO)
    bad = {"content": "", "tool_calls": [{"id": "2", "function": {"name": "t", "arguments": "{oops"}}]}
    llm = FakeLLM(call("nope"), bad, reply("Sorry."))
    await Agent(llm, tools, memory, CFG).respond("x")
    assert llm.calls[1][1][-1]["content"] == "Error: no tool named nope."
    assert "not valid JSON" in llm.calls[2][1][-1]["content"]


async def test_tool_exception_reported(memory, actions):
    reg = ToolRegistry()
    reg.add(Tool("boom", "fails", {"type": "object", "properties": {}}, lambda: 1 / 0))
    llm = FakeLLM(call("boom"), reply("It broke."))
    await Agent(llm, reg, memory, CFG).respond("x")
    assert llm.calls[1][1][-1]["content"].startswith("Error: ZeroDivisionError")


@pytest.mark.parametrize("raw,clean", [
    ("- one\n- two", "one two"),
    ("```py\nx=1\n```Done", "Done"),
    ("Hi 😀 there", "Hi there"),
])
def test_speakable(raw, clean):
    assert speakable(raw) == clean
