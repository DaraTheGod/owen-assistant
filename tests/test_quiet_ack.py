from owen.core.app import quiet_ack


def test_simple_action_is_silent():
    assert quiet_ack("open chrome", "Opening Chrome.", [("open_app", {"name": "chrome"})])
    assert quiet_ack("owen turn the volume up", "Volume 60.", [("volume", {"level": 60})])


def test_errors_are_spoken():
    assert not quiet_ack("open foo", "Sorry, I couldn't find foo.", [("open_app", {"name": "foo"})])
    assert not quiet_ack("open foo", "Error: not found", [("open_app", {"name": "foo"})])


def test_questions_back_are_spoken():
    assert not quiet_ack("play music", "Spotify or YouTube?", [("media", {})])


def test_users_questions_are_answered():
    assert not quiet_ack("what's the volume", "Volume is 40.", [("volume", {})])
    assert not quiet_ack("volume level?", "Volume is 40.", [("volume", {})])


def test_other_tools_are_spoken():
    assert not quiet_ack("weather", "Sunny, 30 degrees.", [("weather", {})])
    assert not quiet_ack("open chrome and the weather", "Done.", [("open_app", {}), ("weather", {})])
    assert not quiet_ack("hello", "Hi there.", [])


def test_custom_silent_set():
    assert quiet_ack("weather", "Sunny.", [("weather", {})], {"weather"})


def test_a_reply_that_wants_something_is_never_just_a_beep():
    """From the real log: Owen asked which video to open and the user only heard a chime."""
    said = "I've searched YouTube for Cambodia \u2014 tell me which video title you want and I'll open it."
    assert not quiet_ack("Searching Cambodia.", said, [("open_website", {})])
    assert not quiet_ack("open youtube", "Want a song? Opening YouTube.", [("open_website", {})])


async def test_an_empty_answer_is_never_reported_as_done(tmp_path):
    from owen.llm.agent import Agent
    from owen.memory.store import MemoryStore
    from owen.skills.base import ToolRegistry
    from tests.conftest import FakeLLM, reply

    def agent(name, *replies):
        return Agent(FakeLLM(*replies), ToolRegistry(), MemoryStore(tmp_path / name), {})
    assert await agent("a.db", reply(""), reply("Here is a plan.")).respond("help me prepare") == "Here is a plan."
    assert "Done" not in await agent("b.db", reply(""), reply("")).respond("help me prepare")


def test_old_reply_limit_in_an_installed_config_is_raised():
    from owen.core.config import upgrade
    assert upgrade({"llm": {"max_tokens": 400}})["llm"]["max_tokens"] == 2000
    assert upgrade({"llm": {"max_tokens": 900}})["llm"]["max_tokens"] == 900


async def test_a_finished_answer_is_spoken_without_another_round(tmp_path, actions):
    from owen.llm.agent import Agent
    from owen.memory.store import MemoryStore
    from owen.skills.base import ToolRegistry, tool
    from tests.conftest import FakeLLM, call, reply
    got = []

    def look(question=""):
        got.append(question)
        return "You're on YouTube." if question != "bad" else "Error: no screen"
    reg = ToolRegistry()
    reg.add(tool("look_at_screen", "Look.", {"question": {"type": "string"}})(look))
    a = Agent(FakeLLM(call("look_at_screen", {"question": "what", "last_step": True})), reg,
              MemoryStore(tmp_path / "a.db"), {})
    assert await a.respond("what do you see") == "You're on YouTube." and got == ["what"] and len(a.llm.calls) == 1
    assert "last_step" in str(a.llm.calls[0][2])
    for args in ({"question": "x", "last_step": False}, {"question": "bad", "last_step": True}):
        a.llm = FakeLLM(call("look_at_screen", args), reply("Then the rest."))
        assert await a.respond("look, then go on") == "Then the rest."
