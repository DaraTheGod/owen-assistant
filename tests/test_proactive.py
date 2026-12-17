"""Proactive alerts (owen/skills/proactive.py): no network, no real notification DB."""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from owen.skills import modes, proactive
from owen.skills.proactive import Battery, Calendar, Downloads, Morning, Proactive, VipMessages, settings

NOW = dt.datetime(2026, 12, 17, 9, 0)
S = settings({})


def test_battery_low_once_and_full_after_a_while():
    b = Battery()
    assert b.check(50, False, NOW, S) == []
    assert "15 percent" in b.check(15, False, NOW, S)[0]
    assert b.check(14, False, NOW, S) == []                 # said once
    assert b.check(100, True, NOW, S) == []                 # just reached full
    later = NOW + dt.timedelta(minutes=31)
    assert "full" in b.check(100, True, later, S)[0]
    assert b.check(100, True, later, S) == []
    assert b.check(None, None, NOW, S) == []                # desktop: no battery


def test_download_finished_after_size_settles(tmp_path):
    (tmp_path / "old.zip").write_bytes(b"x")
    d = Downloads(tmp_path)
    assert d.check() == []
    (tmp_path / "song.mp3.crdownload").write_bytes(b"xx")
    assert d.check() == []                                  # partial: ignored
    (tmp_path / "song.mp3.crdownload").rename(tmp_path / "song.mp3")
    assert d.check() == []                                  # first seen
    assert d.check() == ["Download finished: song."]
    assert d.check() == []


ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART:20261217T090800
DTEND:20261217T100000
SUMMARY:Team call
END:VEVENT
END:VCALENDAR
"""


def test_calendar_warns_ten_minutes_before_once():
    c = Calendar(lambda: ICS)
    assert c.check(NOW - dt.timedelta(minutes=5), S) == []  # 13 min away
    out = c.check(NOW, S)
    assert out == ["Heads up: Team call starts in 8 minutes."]
    assert c.check(NOW + dt.timedelta(minutes=1), S) == []


def _notify_db(path):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE NotificationHandler (RecordId INTEGER, PrimaryId TEXT)")
    con.execute("CREATE TABLE Notification (Id INTEGER, HandlerId INTEGER, Type TEXT, Payload BLOB)")
    con.execute("INSERT INTO NotificationHandler VALUES (1, 'Telegram.TelegramDesktop')")
    con.commit()
    return con


def _toast(con, nid, sender, text):
    xml = f"<toast><visual><binding template='ToastGeneric'><text>{sender}</text><text>{text}</text>" \
          f"</binding></visual></toast>"
    con.execute("INSERT INTO Notification VALUES (?, 1, 'toast', ?)", (nid, xml.encode()))
    con.commit()


def test_vip_message_from_notifications(tmp_path):
    db = tmp_path / "wpn.db"
    con = _notify_db(db)
    _toast(con, 1, "Mom", "old message")
    v = VipMessages(db)
    assert v.check(["mom"]) == []                           # old ones are not news
    _toast(con, 2, "Random Group", "spam")
    _toast(con, 3, "Mom", "call me when you are free please it is about the trip tomorrow")
    out = v.check(["mom"])
    assert out == ["Telegram message from Mom: call me when you are free please it is about..."]
    assert v.check(["mom"]) == []


def test_morning_once_a_day(tmp_path):
    m = Morning(tmp_path / "p.json")
    assert m.due(NOW, S)
    m.done(NOW)
    assert not m.due(NOW, S)
    assert not m.due(NOW.replace(hour=20) + dt.timedelta(days=1), S)   # evening: no briefing
    assert m.due(NOW + dt.timedelta(days=1), S)


class Bus:
    def __init__(self):
        self.got = []

    async def publish(self, topic, **data):
        self.got.append((topic, data))


@pytest.fixture
def quiet_off():
    yield
    modes.STATE.focus = False


async def test_tick_publishes_alerts_and_respects_quiet(tmp_path, monkeypatch, quiet_off):
    async def fake_briefing(context, now):
        return "Good morning."
    monkeypatch.setattr("owen.skills.briefing.build_briefing", fake_briefing)
    bus = Bus()
    cfg = {"proactive": {"downloads_dir": str(tmp_path / "dl")}}
    p = Proactive({"cfg": cfg, "events": bus}, data_dir=tmp_path,
                  battery=lambda: (10, False), ics=lambda: None, notify_db=tmp_path / "none.db")
    modes.STATE.focus = True
    out = await p.tick(NOW)
    assert out == ["Battery is at 10 percent. You may want to plug in."]   # no briefing while quiet
    modes.STATE.focus = False
    assert await p.tick(NOW) == ["Good morning."]
    assert bus.got[0] == ("alert", {"text": out[0]})
    cfg["proactive"]["enabled"] = False
    assert await p.tick(NOW) == []


async def test_setup_and_vip_tools(tmp_path, actions):
    bg: list = []
    ctx = {"cfg": {"proactive": {"vip": ["Boss"]}}, "background": bg, "data_dir": tmp_path}
    set_vip, list_vips = proactive.setup(ctx)
    assert len(bg) == 1
    assert "tell you" in await set_vip.run({"name": "Mom"})
    assert "already" in await set_vip.run({"name": "mom"})
    assert await list_vips.run({}) == "Your VIPs: Boss, Mom."
    assert ctx["proactive"].extra_vips() == ["Mom"]
    assert "Removed" in await set_vip.run({"name": "Mom", "add": False})
