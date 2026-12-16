from owen.voice.audio import pick_input


def dev(name: str, ins: int = 2) -> dict:
    return {"name": name, "max_input_channels": ins}


DEVICES = [
    dev("Microsoft Sound Mapper - Input"),
    dev("System Virtual Line (ASUS Utility)"),
    dev("Microphone Array (Realtek(R) Au"),
    dev("AI Noise-cancelling Input (ASUS"),
    dev("Speakers (Realtek(R) Audio)", ins=0),
]


def test_skips_virtual_default() -> None:
    assert pick_input(DEVICES, 1) == 2


def test_keeps_real_default() -> None:
    assert pick_input(DEVICES, 3) == 3


def test_name_substring() -> None:
    assert pick_input(DEVICES, 1, "noise-cancelling") == 3


def test_index_wins() -> None:
    assert pick_input(DEVICES, 1, 1) == 1


def test_unknown_name_falls_back() -> None:
    assert pick_input(DEVICES, 1, "nope") == 2
