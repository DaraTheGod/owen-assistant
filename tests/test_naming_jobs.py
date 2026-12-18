"""Several jobs in one request: Owen says a few words naming them while they run, so a missing part is heard at once.
One job, or a helper's / routine's steps, stay quiet. The rules for favorites and "again" are in the brief."""
from __future__ import annotations

import asyncio
import json

from owen.core.safety import Safety
from owen.llm.agent import PERSONA, Agent
from tests.conftest import FakeLLM, reply
from tests.test_agent import CFG, make_tools


def several(content: str, *names: str) -> dict:
    return {"content": content, "tool_calls": [
        {"id": str(i), "function": {"name": n, "arguments": json.dumps({})}} for i, n in enumerate(names)]}


async def run(agent: Agent, text: str) -> list[str]:
    said: list[str] = []

    async def notify(line: str) -> None:
        said.append(line)
    agent.notify = notify
    await agent.respond(text)
    await asyncio.sleep(0)
    return said


async def test_two_jobs_are_named_aloud_while_they_run(memory):
    tools, ran = make_tools(play=Safety.AUTO, research=Safety.AUTO)
    llm = FakeLLM(several("Your song and the Cambodia news.", "play", "research"), reply("Done."))
    said = await run(Agent(llm, tools, memory, CFG), "play my song and get the Cambodia news")
    assert said == ["Your song and the Cambodia news."] and sorted(ran) == ["play", "research"]


async def test_one_job_or_no_words_stays_quiet(memory):
    tools, _ = make_tools(play=Safety.AUTO, research=Safety.AUTO)
    one = FakeLLM(several("Let me play that.", "play"), reply("Playing."))
    assert await run(Agent(one, tools, memory, CFG), "play it") == []
    silent = FakeLLM(several("", "play", "research"), reply("Done."))
    assert await run(Agent(silent, tools, memory, CFG), "both") == []


async def test_helpers_and_routines_do_not_name_jobs(memory):
    tools, _ = make_tools(play=Safety.AUTO, research=Safety.AUTO)
    agent = Agent(FakeLLM(several("Song and news.", "play", "research"), reply("Done.")), tools, memory, CFG)
    agent.names_jobs = False
    assert await run(agent, "both") == []


def test_the_brief_says_to_ask_for_favorites_and_repeat_on_again():
    assert "never pick something for them" in PERSONA and "Which song is your favorite?" in PERSONA
    assert "summarize it again" in PERSONA and "with no tool" in PERSONA
