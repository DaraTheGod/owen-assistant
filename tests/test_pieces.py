"""A request is heard piece by piece while the user talks: each pause writes down only what is new, the cloud hears
each piece with the earlier ones as context, and when the user stops only the last piece is left."""
from __future__ import annotations

import asyncio
from concurrent.futures import Future

import numpy as np

from owen.core.state import StateBus
from owen.ui.overlay import subtitle_text
from owen.voice.pieces import RATE, Pieces


def tone(seconds: float, level: float) -> np.ndarray:
    return np.full(int(RATE * seconds), level, dtype=np.float32)


class Laptop:
    """Says which piece it got (by its loudness) and remembers how much audio it had to read."""

    def __init__(self) -> None:
        self.read_seconds: list[float] = []
        self.earlier: list[str] = []

    def __call__(self, audio: np.ndarray, earlier: str) -> str:
        self.read_seconds.append(len(audio) / RATE)
        self.earlier.append(earlier)
        return {0.1: "open YouTube and play my favorite song.", 0.2: "Then summarize the Cambodia news.",
                0.3: "And draw a line house."}[round(float(audio.max()), 1)]


def done(value: str | None) -> Future:
    f: Future = Future()
    f.set_result(value)
    return f


def three_pieces() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    a = tone(5, 0.1)
    b = np.concatenate([a, tone(6, 0.2)])
    c = np.concatenate([b, tone(4, 0.3)])
    return a, b, c


def test_each_pause_writes_down_only_the_new_part() -> None:
    laptop, shown = Laptop(), []
    p = Pieces(laptop, on_text=shown.append)
    for audio in three_pieces():
        p.add(audio)
    assert laptop.read_seconds == [5, 6, 4]                  # never the whole recording again
    assert p.text() == ("open YouTube and play my favorite song. Then summarize the Cambodia news. "
                        "And draw a line house.")
    assert laptop.earlier[2] == "open YouTube and play my favorite song. Then summarize the Cambodia news."
    assert shown[-1].endswith("And draw a line house.")      # the live words grow as the user talks
    assert len(shown) == 3


def test_the_same_recording_twice_adds_nothing() -> None:
    laptop = Laptop()
    p = Pieces(laptop)
    a, _, _ = three_pieces()
    p.add(a)
    p.add(np.concatenate([a, tone(0.1, 0.0)]))               # a sliver after the pause: wait for more
    assert laptop.read_seconds == [5]


def test_the_cloud_hears_each_piece_with_what_came_before() -> None:
    asked: list[tuple[float, str, str]] = []
    cloud = {"open YouTube and play my favorite song.": "Open YouTube and play my favorite song.",
             "Then summarize the Cambodia news.": "Then summarize the Cambodian news.",
             "And draw a line house.": "And draw a line house."}

    def hear(audio: np.ndarray, earlier: str, said: str) -> Future:
        asked.append((len(audio) / RATE, earlier, said))
        return done(cloud[said])
    p = Pieces(Laptop(), hear)
    for audio in three_pieces():
        p.add(audio)
    assert [secs for secs, _, _ in asked] == [5, 6, 4]
    assert asked[1][1] == "open YouTube and play my favorite song."
    assert asyncio.run(p.better()) == ("Open YouTube and play my favorite song. Then summarize the Cambodian news. "
                                       "And draw a line house.")


def test_a_piece_the_cloud_missed_keeps_the_laptop_text() -> None:
    answers = iter([done("Open YouTube and play my favorite song."), done(None), None])
    p = Pieces(Laptop(), lambda a, e, s: next(answers))
    for audio in three_pieces():
        p.add(audio)
    assert asyncio.run(p.better()) == ("Open YouTube and play my favorite song. Then summarize the Cambodia news. "
                                       "And draw a line house.")


def test_no_cloud_at_all_means_the_laptop_text_is_used() -> None:
    p = Pieces(Laptop(), lambda a, e, s: done(None))
    p.add(three_pieces()[0])
    assert asyncio.run(p.better()) is None


def test_better_counts_only_the_pieces_asked_for() -> None:
    p = Pieces(Laptop(), lambda a, e, s: done(s.upper()))
    a, b, _ = three_pieces()
    p.add(a)
    p.add(b)
    assert asyncio.run(p.better(1)) == "OPEN YOUTUBE AND PLAY MY FAVORITE SONG."


def test_the_bus_carries_the_live_words() -> None:
    bus, seen = StateBus(), []
    bus.on_words(seen.append)
    bus.words("open YouTube")
    bus.words("")
    assert seen == ["open YouTube", ""]


def test_long_subtitles_keep_the_newest_words() -> None:
    words = " ".join(f"word{i}" for i in range(100))
    shown = subtitle_text(words, most=60)
    assert shown.startswith("…") and shown.endswith("word99")
    assert len(shown) <= 61 and "word0 " not in shown
    assert subtitle_text("draw a line house") == "draw a line house"
