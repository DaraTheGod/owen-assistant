"""Routines and learned skills (owen/skills/routines.py) with a fake LLM."""
from __future__ import annotations

from owen.skills import routines
from owen.skills.base import Safety, ToolRegistry, tool
from tests.conftest import FakeLLM, call, reply

CFG = {"assistant": {"name": "Owen", "user_title": "sir"}, "agent": {"max_tool_steps": 5}}


def _ctx(tmp_path, llm, seen, confirm=None, said=None):
    reg = ToolRegistry()

    @tool("open_app", "Open an app.", {"name": {"type": "string"}})
    def open_app(name: str) -> str:
        seen.append(("open_app", name))
        return f"Opened {name}."

    @tool("send_message", "Send a message.", {"text": {"type": "string"}}, safety=Safety.CONFIRM)
    def send_message(text: str) -> str:
        seen.append(("send_message", text))
        return "Sent."

    reg.add(open_app)
    reg.add(send_message)

    async def notify(text: str) -> None:
        if said is not None:
            said.append(text)

    async def yes(summary: str) -> bool:
        return True

    ctx = {"llm": llm, "cfg": CFG, "tools": reg, "confirm": confirm or yes,
           "notify": notify, "jobs": None, "routines": tmp_path / "r.db"}
    for t in routines.setup(ctx):
        reg.add(t)
    return ctx, reg


def test_store_crud_and_trigger(tmp_path):
    s = routines.RoutineStore(tmp_path / "r.db")
    s.save("good night", [{"tool": "open_app", "args": {"name": "x"}}])
    assert s.get("good night")["steps"][0]["tool"] == "open_app"
    assert s.match_trigger("Good night") == "good night"
    assert s.match_trigger("run my good night routine") == "good night"
    assert s.match_trigger("what time is it") is None
    assert s.rename("good night", "bedtime")
    assert s.get("good night") is None and s.get("bedtime")
    assert s.delete("bedtime") and s.list() == []


async def test_create_and_run_routine(tmp_path, actions):
    seen: list = []
    llm = FakeLLM(reply('[{"tool":"open_app","args":{"name":"notepad"}},'
                        '{"tool":"open_app","args":{"name":"calc"}}]'))
    ctx, reg = _ctx(tmp_path, llm, seen)
    out = await reg.get("create_routine").run({"name": "work", "instructions": "open notepad and calc"})
    assert "Saved routine 'work'" in out
    out = await reg.get("run_routine").run({"name": "work"})
    assert seen == [("open_app", "notepad"), ("open_app", "calc")]
    assert "list_routines" not in out
    assert "work" in await reg.get("list_routines").run({})


async def test_create_rejects_unknown_tool(tmp_path, actions):
    llm = FakeLLM(reply('[{"tool":"format_disk","args":{}}]'))
    ctx, reg = _ctx(tmp_path, llm, [])
    out = await reg.get("create_routine").run({"name": "bad", "instructions": "x"})
    assert "couldn't make" in out
    assert ctx["routine_store"].get("bad") is None


async def test_decline_stops_routine(tmp_path, actions):
    seen: list = []

    async def deny(summary: str) -> bool:
        return False

    ctx, reg = _ctx(tmp_path, FakeLLM(), seen, confirm=deny)
    ctx["routine_store"].save("ping", [{"tool": "send_message", "args": {"text": "hi"}},
                                       {"tool": "open_app", "args": {"name": "calc"}}])
    out = await reg.get("run_routine").run({"name": "ping"})
    assert "didn't confirm" in out
    assert seen == []


async def test_learn_skill_then_replay_with_params(tmp_path, actions):
    seen: list = []
    llm = FakeLLM(call("open_app", {"name": "notepad"}), reply("Done."),
                  reply('{"params":["app"],"steps":[{"tool":"open_app","args":{"name":"{app}"}}]}'))
    ctx, reg = _ctx(tmp_path, llm, seen, said=[])
    out = await reg.get("learn_skill").run({"name": "open thing", "goal": "open notepad"})
    assert "learned 'open thing'" in out and "app" in out
    assert ctx["routine_store"].get("open thing")["kind"] == "learned"
    assert "I need: app" in await reg.get("run_routine").run({"name": "open thing"})
    await reg.get("run_routine").run({"name": "open thing", "params": {"app": "calc"}})
    assert seen[-1] == ("open_app", "calc")


async def test_unknown_routine(tmp_path, actions):
    ctx, reg = _ctx(tmp_path, FakeLLM(), [])
    assert "don't have" in await reg.get("run_routine").run({"name": "nope"})
