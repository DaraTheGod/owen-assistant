"""Phase 6: long-term facts, recall, episodes."""
from __future__ import annotations

import asyncio
import re
import time

import pytest

from owen.llm.agent import Agent
from owen.llm.client import LLMClient
from owen.skills import memory_tools
from owen.skills.base import ToolRegistry
from tests.conftest import FakeLLM, call, reply

CFG = {"assistant": {"name": "Owen", "user_title": "sir"}, "agent": {"max_tool_steps": 4},
       "memory": {"recall_k": 4, "episode_every": 6, "min_score": 0.3}}

VOCAB = ["sister", "sophea", "coffee", "black", "music", "jazz", "work", "gym", "monday", "brother"]


def bow(text: str) -> list[float]:
    words = re.findall(r"[a-z]+", text.lower())
    return [float(sum(w.startswith(v) for w in words)) for v in VOCAB]


class EmbedLLM(FakeLLM):
    """FakeLLM that also embeds with a tiny bag-of-words model."""

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [bow(t) for t in texts]


def registry(memory, llm) -> ToolRegistry:
    reg = ToolRegistry()
    for t in memory_tools.make_tools(memory, llm, CFG):
        reg.add(t)
    return reg


# ------------------------------------------------------------------ store
def test_facts_crud_and_keyword_search(memory):
    fid, st = memory.add_fact("The user's sister is called Sophea.")
    assert st == "added"
    assert memory.add_fact("the user's sister is called sophea")[1] == "exists"
    memory.add_fact("The user drinks black coffee.")
    hits = memory.search_facts("what is my sister's name")
    assert hits and "Sophea" in hits[0]["text"]
    assert memory.search_facts("weather tomorrow") == []
    assert memory.delete_fact(fid) and not memory.delete_fact(fid)
    assert [f["text"] for f in memory.list_facts()] == ["The user drinks black coffee."]
    memory.clear_facts()
    assert memory.list_facts() == []


def test_vector_search_and_update(memory):
    memory.add_fact("The user likes jazz music.", bow("likes jazz music"))
    memory.add_fact("The user goes to the gym on Monday.", bow("gym monday"))
    hits = memory.search_facts("put on some jazz", bow("jazz"))
    assert hits[0]["text"].startswith("The user likes jazz")
    _, st = memory.add_fact("The user loves jazz music a lot.", bow("jazz music"))
    assert st == "updated"
    assert len(memory.list_facts()) == 2


def test_turns_after_and_episodes(memory):
    for i in range(3):
        memory.add_turn("user", f"hi {i}")
    turns = memory.turns_after(0)
    assert [t["content"] for t in turns] == ["hi 0", "hi 1", "hi 2"]
    assert memory.summarized_upto() == 0
    memory.add_episode("2026-12-16", "Talked about jazz music.", turns[-1]["id"], bow("jazz music"))
    assert memory.summarized_upto() == turns[-1]["id"]
    assert memory.turns_after(memory.summarized_upto()) == []
    hits = memory.search_episodes("jazz", bow("jazz"))
    assert hits and "2026-12-16" in hits[0]["text"]
    memory.clear()                       # clears turns only
    assert memory.list_episodes()


# ------------------------------------------------------------------ tools
async def test_remember_and_list(memory):
    reg = registry(memory, EmbedLLM())
    assert await reg.get("remember").fn(fact="My sister is Sophea") == "Got it, I'll remember that."
    assert await reg.get("remember").fn(fact="my sister is sophea") == "I already remember that."
    assert "Sophea" in reg.get("what_do_you_remember").fn()


@pytest.mark.parametrize("fact", ["My email password is hunter2", "my PIN is 4321",
                                  "card 4111 1111 1111 1111", "the wifi passcode is abc"])
async def test_remember_refuses_secrets(memory, fact):
    out = await registry(memory, FakeLLM()).get("remember").fn(fact=fact)
    assert out == memory_tools.REFUSE and memory.list_facts() == []


def test_empty_list(memory):
    assert "don't have any" in registry(memory, FakeLLM()).get("what_do_you_remember").fn()


@pytest.mark.parametrize("answer", [True, False])
async def test_forget_needs_confirm(memory, actions, answer):
    memory.add_fact("The user's sister is called Sophea.")
    llm = FakeLLM()
    asked: list[str] = []

    async def confirm(text: str) -> bool:
        asked.append(text)
        return answer

    agent = Agent(llm, registry(memory, llm), memory, CFG, confirm=confirm)
    out = await agent.run_tool("forget", {"query": "my sister"})
    assert asked == ["Forget what I know about my sister"]
    assert (memory.list_facts() == []) is answer
    assert ("Forgotten" in out) is answer


def test_setup_without_memory():
    assert memory_tools.setup({"memory": None}) == []
    assert memory_tools.setup({"memory": object()}) == []


# ------------------------------------------------------------------ agent
async def test_recall_injected_into_system_prompt(memory):
    memory.add_fact("The user's sister is called Sophea.", bow("sister sophea"))
    memory.add_fact("The user goes to the gym on Monday.", bow("gym monday"))
    llm = EmbedLLM(reply("Sophea, sir."))
    await Agent(llm, ToolRegistry(), memory, CFG).respond("what's my sister's name?")
    system = llm.calls[0][1][0]["content"]
    assert "Things you remember" in system and "Sophea" in system
    assert "gym" not in system


async def test_no_recall_block_without_facts(memory):
    llm = FakeLLM(reply("Hello."))
    await Agent(llm, ToolRegistry(), memory, CFG).respond("hello")
    assert "Things you remember" not in llm.calls[0][1][0]["content"]


async def test_remember_via_agent_loop(memory):
    llm = FakeLLM(call("remember", {"fact": "The user's brother is Dara."}), reply("Noted."))
    await Agent(llm, registry(memory, llm), memory, CFG).respond("my brother is Dara")
    assert [f["text"] for f in memory.list_facts()] == ["The user's brother is Dara."]


async def test_episode_after_n_messages(memory):
    llm = EmbedLLM(reply("a"), reply("b"), reply("c"), reply("Talked about jazz."))
    agent = Agent(llm, ToolRegistry(), memory, CFG)
    for q in ("play jazz", "louder", "thanks"):
        await agent.respond(q)
    await agent.episode_task
    eps = memory.list_episodes()
    assert len(eps) == 1 and eps[0]["summary"] == "Talked about jazz."
    assert eps[0]["upto_turn"] == memory.summarized_upto()
    assert llm.calls[-1][0] == "fast" and "play jazz" in llm.calls[-1][1][1]["content"]


async def test_episode_when_day_changes(memory):
    old = time.time() - 2 * 86400
    for i in range(4):
        memory.add_turn("user", f"old {i}")
    memory._conn.execute("UPDATE turns SET ts=?", (old,)); memory._conn.commit()
    llm = FakeLLM(reply("ok"), reply("Yesterday's chat."))
    agent = Agent(llm, ToolRegistry(), memory, CFG)
    await agent.respond("new day")
    await agent.episode_task
    assert memory.list_episodes()[0]["summary"] == "Yesterday's chat."


async def test_embed_none_without_model():
    client = LLMClient({"providers": {}, "routes": {}}, None)
    assert await client.embed(["x"]) is None
