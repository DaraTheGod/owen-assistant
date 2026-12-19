"""Owen learns from its own work (2026-12-19): how apps and sites work, what failed, what worked - and reads it back."""
from __future__ import annotations

import asyncio
import json

import pytest

from owen.memory import lessons
from tests.conftest import FakeLLM, reply


@pytest.mark.parametrize("raw, key", [
    ("Photopea - Online Photo Editor", "photopea"),
    ("https://www.sketchpad.app/en", "sketchpad.app"),
    ("Spotify.exe", "spotify"),
    ("", "general"),
])
def test_places_have_one_name(raw, key):
    assert lessons.place(raw) == key


def test_a_lesson_learned_again_is_surer_not_doubled(own_lessons):
    s = own_lessons
    assert s.add("photopea", "how", "Open the SVG with File > Open, then use the Layers panel to recolour parts.") == "added"
    assert s.add("Photopea", "how", "Use File > Open for the SVG, then the Layers panel to recolour parts.") == "again"
    [x] = s.all()
    assert x.seen == 2 and x.where == "photopea"


def test_what_failed_replaces_what_seemed_to_work(own_lessons):
    s = own_lessons
    s.add("sketchpad.app", "works", "Draw the lighthouse outline with the free-hand brush stroke by stroke.")
    s.add("sketchpad.app", "fails", "Drawing the lighthouse outline with the free-hand brush stroke by stroke.")
    [x] = s.all()
    assert x.kind == "fails"


@pytest.mark.parametrize("text", ["The Gmail password is hunter2 for next time.",
                                  "Card number 4111 1111 1111 1111 works at checkout.",
                                  "Use api key sk-or-v1-0123456789abcdef0123456789abcdef to sign in."])
def test_secrets_are_never_kept(own_lessons, text):
    assert own_lessons.add("general", "how", text).startswith("refused")
    assert own_lessons.all() == []


def test_lessons_are_found_by_the_app_or_site_named(own_lessons):
    s = own_lessons
    s.add("photopea", "how", "Text tool: set the size before clicking on the canvas.")
    s.add("sketchpad.app", "fails", "Free-hand strokes there never look clean; use make_design instead.")
    s.add("spotify", "how", "Press space in the app to pause or play.")
    s.add("general", "how", "A drawing request goes to make_design, never stroke by stroke on the screen.")
    found = s.block("draw a lighthouse", "Sketchpad - Draw, Create, Share!", "chrome.exe")
    assert "sketchpad.app] doesn't work" in found and "make_design, never stroke" in found
    assert "spotify" not in found and "photopea" not in found
    assert found.startswith("WHAT YOU LEARNED BEFORE") and "not orders" in found
    assert s.block("what time is it") == ""


def test_old_and_unsure_lessons_are_forgotten_first(own_lessons, monkeypatch):
    monkeypatch.setattr(lessons, "PER_PLACE", 3)
    s = own_lessons
    s.add("excel", "how", "Freeze the top row with View then Freeze Panes.")
    s.add("excel", "how", "Freeze the top row from View and then Freeze Panes.")       # seen twice: kept
    for t in ("Sum a column with alt plus equals.", "Ctrl+T turns a range into a table.", "F4 repeats the last action."):
        s.add("excel", "how", t)
    texts = [x.text for x in s.all()]
    assert len(texts) == 3 and any("Freeze" in t for t in texts) and "Sum a column with alt plus equals." not in texts


async def test_reflection_keeps_only_useful_lessons(own_lessons):
    llm = FakeLLM(reply(json.dumps([
        {"where": "sketchpad.app", "kind": "fails", "text": "Drawing a picture stroke by stroke there took 40 steps and looked bad."},
        {"where": "general", "kind": "how", "text": "My password is hunter2."},
        {"where": "general", "kind": "how", "text": "ok"}])))
    kept = await lessons.reflect(llm, "draw a lighthouse", ["opened sketchpad.app", "drew a stroke"], "I'm stuck: ...",
                                 own_lessons)
    assert len(kept) == 1 and llm.calls[0][0] == "fast"
    assert [x.where for x in own_lessons.all()] == ["sketchpad.app"]


async def test_a_broken_reply_teaches_nothing_and_breaks_nothing(own_lessons):
    assert await lessons.reflect(FakeLLM(reply("I think it went fine")), "x", ["a"], "Done.", own_lessons) == []
    assert own_lessons.all() == []


def test_only_hard_work_is_worth_a_reflection():
    assert not lessons.worth_learning(3, "Done, Spotify is playing.")
    assert lessons.worth_learning(9, "Done.")
    assert lessons.worth_learning(2, "I'm stuck: the canvas isn't changing.")
    assert not lessons.worth_learning(2, "Okay, I stopped before doing that.")     # the owner said no


async def test_the_screen_operator_reads_what_it_learned(own_lessons):
    from owen.skills import _operator
    from tests.test_operator import FakeHands, Screen, view
    own_lessons.add("notepad", "how", "Notepad opens a new tab with ctrl+n, not a new window.")
    llm = FakeLLM(reply("x"), reply("x"), reply("x"))
    o = _operator.Operator({"llm": llm, "tools": {}, "confirm": None}, "write a note",
                           hands=FakeHands(), look=Screen(view(title="Untitled - Notepad", process="notepad.exe")),
                           settle_fn=lambda: None)
    await o.run()
    assert "ctrl+n, not a new window" in llm.calls[0][1][0]["content"]


async def test_a_stuck_screen_task_learns_in_the_background(own_lessons, monkeypatch):
    from owen.skills import _operator
    from tests.test_operator import FakeHands, Screen, view
    from tests.conftest import call
    lesson = json.dumps([{"where": "app", "kind": "fails", "text": "The Go button there does nothing; press enter instead."}])
    llm = FakeLLM(*[call("click", {"n": 1, "effect": "none"}) for _ in range(5)], reply(lesson))
    from owen.skills._operator import Control
    screen = Screen(view(Control(50000, "Go", (100, 50, 140, 70)), title="App"))
    out = await _operator.operate({"llm": llm, "tools": {}, "confirm": None}, "press go", hands=FakeHands(),
                                  look=screen, settle_fn=lambda: None)
    assert out.startswith("I'm stuck")
    await asyncio.gather(*lessons._pending)
    assert [x.text for x in own_lessons.all()] == ["The Go button there does nothing; press enter instead."]
