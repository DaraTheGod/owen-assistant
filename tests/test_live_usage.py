"""Owen's own count of the live-hearing credit, per key (AssemblyAI has no balance API)."""
from __future__ import annotations

import asyncio
import json

import numpy as np

from owen.voice.live import Live, message
from owen.voice.live_usage import LiveUsage, classify, describe, key_id
from tests.test_live import FakeService


def test_each_key_has_its_own_count_and_the_key_is_never_stored(tmp_path):
    u = LiveUsage(tmp_path / "live_usage.json")
    u.add("old-key", 3600)
    u.add("old-key", 1800)
    r = u.report("old-key", price=0.45, credit=50)
    assert r["seconds"] == 5400 and r["sessions"] == 2 and abs(r["used_usd"] - 0.675) < 1e-9
    assert abs(r["left_usd"] - 49.325) < 1e-9 and round(r["hours_left"]) == 110
    assert u.report("new-key")["seconds"] == 0                   # a new account starts fresh
    raw = (tmp_path / "live_usage.json").read_text()
    assert "old-key" not in raw and key_id("old-key") in raw
    assert "$0.68 used of $50" in describe(r)


def test_a_refused_key_is_remembered_then_cleared(tmp_path):
    u = LiveUsage(tmp_path / "live_usage.json")
    u.problem("k", "AssemblyAI says this key is out of credit")
    assert u.refused_lately("k") and "new AssemblyAI account" in describe(u.report("k"))
    u.problem("k", "")
    assert not u.refused_lately("k") and not u.report("k")["problem"]


def test_refusals_in_words():
    assert "out of credit" in classify(402)
    assert "out of credit" in classify(None, "Insufficient account balance")
    assert "didn't accept" in classify(401)
    assert classify(None, "Too many concurrent sessions") == ""


async def test_the_service_bill_is_counted():
    service = FakeService(["hi"], "Hi.")
    billed: list[float] = []

    async def terminate(text: str) -> None:              # the service reports the billed time when it ends
        service.sent.append(json.loads(text)["type"])
        if service.sent[-1] == "Terminate":
            service.inbox.put_nowait(message("Termination", session_duration_seconds=7.5))
    service.send_str = terminate
    live = Live(asyncio.get_running_loop(), "k", connect=service.connect, on_billed=billed.append)
    live.start()
    live.feed(np.ones(1280, dtype=np.int16))
    await asyncio.sleep(0.05)
    await live.close()
    assert billed == [7.5]


async def test_a_refused_connection_is_reported():
    problems: list[str] = []

    async def refuse(url, headers):  # noqa: ANN001, ANN202
        e = Exception("handshake")
        e.status = 401
        raise e
    live = Live(asyncio.get_running_loop(), "k", connect=refuse, on_problem=problems.append)
    live.start()
    assert await live.settle(timeout=0.5) is None
    assert problems == ["AssemblyAI didn't accept this key"]
