from owen.voice.stt import is_echo

SAID = "Done, I've closed Chrome. Anything else?"


def test_own_sentence_is_echo() -> None:
    assert is_echo("I've closed Chrome", SAID)
    assert is_echo("closed", SAID)
    assert is_echo("anything else", SAID)
    assert is_echo("done I've closed chrome anything else", SAID)


def test_real_speech_is_not_echo() -> None:
    assert not is_echo("open spotify and play some jazz", SAID)
    assert not is_echo("chrome closed", SAID)


def test_answers_never_dropped() -> None:
    said = "Send it to Dara? Say yes or no."
    assert not is_echo("yes", said)
    assert not is_echo("no", said)


def test_empty() -> None:
    assert not is_echo("", SAID)
    assert not is_echo("hello", "")
