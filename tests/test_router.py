from __future__ import annotations

import pytest

from owen.core import phrases
from owen.core.safety import Safety
from owen.llm.agent import Agent
from owen.llm.router import Match, Router, clean
from tests.conftest import FakeLLM
from tests.test_agent import CFG, make_tools


@pytest.mark.parametrize("text, expected", [
    # Phase 2 done-criteria
    ("Play lo-fi on YouTube", Match("play_on_youtube", {"query": "lo-fi"})),
    ("volume down", Match("volume", {"action": "down"})),
    ("Open Telegram.", Match("open_app", {"name": "telegram"})),
    ("remind me in 5 min", Match("set_timer", {"minutes": 5, "seconds": 0})),
    # more fast-path phrases
    ("Hey Owen, can you turn the volume up by ten percent please", Match("volume", {"action": "up", "amount": 10})),
    ("set volume to 40", Match("volume", {"action": "set", "amount": 40})),
    ("mute", Match("volume", {"action": "mute"})),
    ("next song", Match("media", {"action": "next"})),
    ("pause the music", Match("media", {"action": "pause"})),
    ("remind me to stretch in 2 hours", Match("set_timer", {"minutes": 120, "seconds": 0, "label": "stretch"})),
    ("set a timer for 90 seconds", Match("set_timer", {"minutes": 1, "seconds": 30})),
    ("open youtube", Match("open_website", {"site": "youtube"})),
    ("open github.com", Match("open_website", {"site": "github.com"})),
    ("open your settings", Match("open_settings")),
    ("close spotify", Match("close_app", {"name": "spotify"})),
    ("what's the weather in Phnom Penh", Match("weather", {"city": "phnom penh"})),
    ("how's my battery", Match("battery")),
])
def test_fast_path_matches(text: str, expected: Match) -> None:
    assert Router().match(text) == expected


@pytest.mark.parametrize("text", [
    "open Telegram and message Dara",       # compound -> agent
    "open the file I edited yesterday",     # needs search -> agent
    "write an email to my boss",            # no rule
    "what is the capital of France",
    "open my",                              # cut off -> agent / keep listening, never MyASUS
    "open it",                              # follow-up -> agent uses context
])
def test_agent_cases_are_not_matched(text: str) -> None:
    assert Router().match(text) is None


def test_unavailable_tool_and_disabled_router() -> None:
    assert Router(available=lambda n: n != "battery").match("battery level") is None
    assert Router(enabled=False).match("volume down") is None


def test_clean_strips_wake_and_politeness() -> None:
    assert clean("Okay Owen, could you please open chrome for me please!") == "open chrome"


async def test_direct_makes_no_llm_call(memory, actions) -> None:
    tools, ran = make_tools(volume=Safety.AUTO)
    llm = FakeLLM()
    agent = Agent(llm, tools, memory, CFG)
    m = Router().match("volume down")
    assert m is not None
    out = await agent.direct("volume down", m.tool, {})
    assert ran == ["volume"] and out == "volume ok"
    assert llm.calls == []


async def test_direct_confirm_declined(memory, actions) -> None:
    tools, ran = make_tools(close_app=Safety.CONFIRM)
    async def no(_: str) -> bool:
        return False
    agent = Agent(FakeLLM(), tools, memory, CFG, confirm=no)
    out = await agent.direct("close it", "close_app", {})
    assert out in phrases.POOLS["declined"] and ran == []
