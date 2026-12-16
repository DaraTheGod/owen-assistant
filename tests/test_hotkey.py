import pytest

from owen.core.hotkey import parse_hotkey


def test_default_combo() -> None:
    assert parse_hotkey("ctrl+alt+o") == (2 | 1, ord("O"))


def test_named_keys_and_spaces() -> None:
    assert parse_hotkey("Win + Shift + F5") == (8 | 4, 0x74)
    assert parse_hotkey("ctrl+space") == (2, 0x20)


@pytest.mark.parametrize("bad", ["", "ctrl+alt", "ctrl+nope", "o+p"])
def test_bad_combo(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_hotkey(bad)
