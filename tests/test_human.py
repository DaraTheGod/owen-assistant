"""Owen as a person to talk to: knows the user's profile, never says things the same way, puts the mouse away."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import random

import pytest

from owen.core import phrases
from owen.llm.agent import Agent
from owen.memory.profile import Profile, about_me, find_file, split
from owen.skills import _input, _mouse
from owen.skills.base import ToolRegistry
from tests.conftest import FakeLLM, reply

TEXT = """# About me
I am Sam, a student from Battambang who builds small web apps.

## Projects
### Rice Map
Rice Map is a map of farms, made with Next.js and Postgres for a school team.

### Night Market
Night Market is a shop demo with QR payment, written in Laravel and PHP.

## Private
My wifi password is hunter2 and nobody should ever read this line.
I like long walks and quiet evenings by the river.
"""


@pytest.fixture
def profile(tmp_path):
    f = tmp_path / "PROFILE.md"
    f.write_text(TEXT, encoding="utf-8")
    return Profile(f, tmp_path / "profile.json", FakeLLM(reply("Sam, a student.\nNAMES: Rice Map, Battambang")))


# ---------------------------------------------------------------- profile
def test_split_keeps_headings_and_drops_secrets():
    parts = split(TEXT)
    assert [p.title for p in parts][1] == "About me > Projects > Rice Map"
    assert "hunter2" not in "".join(p.text for p in parts) and "quiet evenings" in parts[-1].text


def test_long_parts_are_cut():
    parts = split("# A\n" + "some words here\n" * 400)
    assert len(parts) > 3 and all(len(p.text) <= 1600 for p in parts)


async def test_brief_is_written_once_per_version(profile):
    assert profile.refresh() and "Sam" in profile.brief            # usable before the model has read it
    await profile.prepare()
    assert profile.brief == "Sam, a student." and profile.names == "Rice Map, Battambang"
    again = Profile(profile.path, profile.cache, None)
    again.refresh()
    assert again.names == "Rice Map, Battambang"
    profile.path.write_text(TEXT + "\n# New\nI now work at a bank in Phnom Penh since last week.", encoding="utf-8")
    assert profile.refresh() and "bank" in profile.parts[-1].text


def test_only_fitting_parts_are_added(profile):
    profile.refresh()
    assert [p.title[-12:] for p in profile.relevant("tell me about the night market laravel shop")] == ["Night Market"]
    assert profile.relevant("play some music") == []


async def test_agent_knows_the_user(profile, memory):
    llm = FakeLLM(reply("Hello."))
    agent = Agent(llm, ToolRegistry(), memory, {})
    agent.profile = profile
    profile.refresh()
    agent.opened_with = "How was the day?"
    await agent.respond("good, and the rice map farms are done")
    system = llm.calls[-1][1][0]["content"]
    assert "WHO THE USER IS" in system and "map of farms" in system and "How was the day?" in system
    assert agent.opened_with == ""


async def test_about_me(profile):
    profile.refresh()
    assert "Laravel" in await about_me(profile, "night market")


def test_no_profile_is_fine(tmp_path):
    p = Profile(None, tmp_path / "c.json")
    assert not p.refresh() and p.block("hi") == ""


def test_installer_note_is_followed(tmp_path, monkeypatch):
    from owen.skills import files
    monkeypatch.setattr(files, "known_folder", lambda name: tmp_path / "none")
    me, data = tmp_path / "my profile.md", tmp_path / "data"
    data.mkdir()
    assert find_file({}, tmp_path / "app", data) is None
    me.write_text("x", encoding="utf-8")
    (data / "profile_path.txt").write_text(f"{me}\r\n", encoding="utf-8-sig")
    assert find_file({}, tmp_path / "app", data) == me


# ---------------------------------------------------------------- words
def test_never_twice_the_same_in_a_row():
    for kind in phrases.POOLS:
        said = [phrases.pick(kind, who="", label="tea") for _ in range(30)]
        assert all(a != b for a, b in zip(said, said[1:])) and "{" not in "".join(said)


def test_every_confirm_wording_is_a_clear_question():
    assert all(p.endswith("?") for p in phrases.POOLS["confirm"])


async def test_hello_is_new_and_remembered(memory, tmp_path):
    f = tmp_path / "g.json"
    assert await phrases.hello(FakeLLM(reply("Evening. What's first?")), memory, "", f) == "Evening. What's first?"
    llm = FakeLLM(reply("Evening. What's first?"))                  # the model repeats itself
    second = await phrases.hello(llm, memory, "", f)
    assert second != "Evening. What's first?" and "Evening. What's first?" in llm.calls[0][1][1]["content"]
    assert len(json.loads(f.read_text(encoding="utf-8"))) == 2


async def test_hello_without_internet(memory, tmp_path):
    class Slow:
        async def chat(self, *a, **k):
            await asyncio.sleep(5)
    text = await phrases.hello(Slow(), memory, "", tmp_path / "g.json", "boss", limit=0.05)
    assert text in {p.replace("{who}", ", boss") for p in phrases.POOLS[phrases.part_of_day(dt.datetime.now())]}


def test_silence_at_the_end_is_cut():
    import numpy as np

    from owen.voice.tts import trim_end
    s = np.concatenate([np.ones(1000), np.zeros(20000)]).astype(np.float32)
    assert 1000 < len(trim_end(s, 24000)) < 5000


# ---------------------------------------------------------------- mouse
def test_looks_at_the_window_that_gets_the_click(monkeypatch):
    look = _mouse._Look()
    look._known = {7: ([(0, 0, 100, 100)], [(200, 0, 900, 600)], [(0, 0, 50, 50)]), 8: ([], [], [])}
    monkeypatch.setattr(_input, "window_at", lambda x, y: 7 if y < 700 else 8)
    assert not look.quiet(10, 10) and not look.quiet(300, 300) and look.quiet(150, 50) and look.quiet(10, 800)
    assert look.no_button(300, 300) and look.open_menu(10, 10) and not look.open_menu(80, 80)


def test_spot_is_quiet_random_and_away():
    area, start = (0, 0, 1920, 1040), (900, 500)
    spots = {_mouse.choose(area, start, lambda x, y: x > 1000, random.Random(i)) for i in range(20)}
    assert len(spots - {None}) > 10
    assert all(x > 1000 and x <= 1860 and 60 <= y <= 980 for x, y in spots - {None})
    assert _mouse.choose(area, start, lambda x, y: False) is None


@pytest.mark.parametrize("cursor,menu,moved", [((500, 500), False, True), ((700, 400), False, False), ((500, 500), True, False)])
def test_mouse_left_alone_when_in_use(monkeypatch, cursor, menu, moved):
    class Look:
        def quiet(self, x, y):
            return True

        def open_menu(self, x, y):
            return menu
    put = []
    monkeypatch.setattr(_mouse, "_Look", Look)
    monkeypatch.setattr(_mouse, "_magnified", lambda: False)
    monkeypatch.setattr(_mouse, "work_area", lambda p: (0, 0, 1920, 1040))
    monkeypatch.setattr(_mouse, "cursor", lambda: cursor)
    monkeypatch.setattr(_mouse.ctypes.windll.user32, "SetCursorPos", lambda x, y: put.append((x, y)), raising=False)
    monkeypatch.setattr(_input, "last_put", (500, 500))
    assert (_mouse.rest() is not None) is moved and bool(put) is moved and _input.last_put is None
