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
