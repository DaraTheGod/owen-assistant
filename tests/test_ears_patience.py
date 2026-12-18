"""The cloud hearer gets more time for a long request, so a list of several jobs isn't left to the weaker laptop text."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import numpy as np

from owen.voice import ears
from owen.voice.ears import RATE, patience


def test_short_requests_keep_the_quick_limit() -> None:
    assert patience(0) == 3.0
    assert 3.0 < patience(5) < 4.0


def test_long_requests_wait_longer_but_not_forever() -> None:
    assert 5.5 <= patience(20) <= 6.5           # the 16:55 request was about 20 s and timed out at 3 s
    assert patience(60) == 10.0


class SlowEars:
    """Answers after `delay` seconds, like a cloud model busy with a long clip."""

    def __init__(self, delay: float) -> None:
        self.delay = delay

    async def chat(self, route: str, messages: list, essential: bool = True) -> SimpleNamespace:
        await asyncio.sleep(self.delay)
        return SimpleNamespace(message={"content": "play my favorite song and then draw a line house"})


def test_a_long_clip_is_heard_when_the_cloud_takes_four_seconds(monkeypatch) -> None:
    waited: list[float] = []
    real_wait_for = asyncio.wait_for

    async def fast_wait_for(coro, timeout):  # noqa: ANN001 - don't really sleep in tests
        waited.append(timeout)
        return await real_wait_for(coro, None)

    monkeypatch.setattr(ears.asyncio, "wait_for", fast_wait_for)
    long_clip = np.zeros(20 * RATE, dtype=np.float32)
    text = asyncio.run(ears.hear(SlowEars(0), long_clip, "nothing"))
    assert waited and waited[0] > 4.0
    assert "line house" in text


def test_a_long_request_still_goes_to_the_cloud() -> None:
    assert ears.MAX_SECONDS >= 60
