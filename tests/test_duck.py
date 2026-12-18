"""Music goes down while Owen talks and back up after; Owen's own voice and silent apps are left alone. Fake
sessions only: the tests never change a real volume."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from owen.voice.duck import Duck


class Volume:
    def __init__(self, v: float) -> None:
        self.v = v

    def GetMasterVolume(self) -> float:  # noqa: N802 - Windows' name
        return self.v

    def SetMasterVolume(self, v: float, ctx) -> None:  # noqa: ANN001, N802
        self.v = v


def session(key: str, pid: int, volume: float, playing: bool = True) -> SimpleNamespace:
    return SimpleNamespace(InstanceIdentifier=key, ProcessId=pid, State=1 if playing else 0,
                           SimpleAudioVolume=Volume(volume))


def laptop() -> dict[str, SimpleNamespace]:
    return {"youtube": session("youtube", 10, 0.8), "owen": session("owen", 99, 1.0),
            "spotify": session("spotify", 11, 0.6, playing=False), "system": session("system", 0, 1.0)}


def test_only_other_apps_that_play_go_down_and_come_back(tmp_path) -> None:
    apps = laptop()
    d = Duck(0.2, tmp_path / "ducked.json", sessions=lambda: list(apps.values()), own_pid=99)
    assert d.down().result() == 1
    assert abs(apps["youtube"].SimpleAudioVolume.v - 0.16) < 1e-9
    assert apps["owen"].SimpleAudioVolume.v == 1.0                 # Owen's own voice
    assert apps["spotify"].SimpleAudioVolume.v == 0.6              # silent: untouched
    assert apps["system"].SimpleAudioVolume.v == 1.0
    assert (tmp_path / "ducked.json").exists()                     # remembered in case Owen stops now
    assert d.up().result() == 1
    assert abs(apps["youtube"].SimpleAudioVolume.v - 0.8) < 1e-9
    assert not (tmp_path / "ducked.json").exists()


def test_lowering_twice_does_not_lower_further(tmp_path) -> None:
    apps = laptop()
    d = Duck(0.2, None, sessions=lambda: list(apps.values()), own_pid=99)
    d.down().result()
    d.down().result()                                              # the next sentence of the same reply
    d.up().result()
    assert abs(apps["youtube"].SimpleAudioVolume.v - 0.8) < 1e-9


def test_a_volume_the_user_changed_meanwhile_is_left_as_they_set_it(tmp_path) -> None:
    apps = laptop()
    d = Duck(0.2, None, sessions=lambda: list(apps.values()), own_pid=99)
    d.down().result()
    apps["youtube"].SimpleAudioVolume.v = 0.5                      # the user turned it up during the reply
    assert d.up().result() == 0
    assert apps["youtube"].SimpleAudioVolume.v == 0.5


def test_sound_left_low_by_a_stopped_owen_comes_back_at_start(tmp_path) -> None:
    apps = laptop()
    store = tmp_path / "ducked.json"
    Duck(0.2, store, sessions=lambda: list(apps.values()), own_pid=99).down().result()
    # Owen stopped here, mid-sentence; the next start:
    assert Duck(0.2, store, sessions=lambda: list(apps.values()), own_pid=99).recover().result() == 1
    assert abs(apps["youtube"].SimpleAudioVolume.v - 0.8) < 1e-9


def test_a_broken_mixer_never_breaks_speaking() -> None:
    def broken() -> list:
        raise OSError("no audio service")
    assert Duck(0.2, None, sessions=broken).down().result() == 0


async def test_owen_brings_the_sound_back_only_after_his_last_reply() -> None:
    from owen.core.app import Owen
    apps = laptop()
    o = Owen.__new__(Owen)
    o.duck = Duck(0.2, None, sessions=lambda: list(apps.values()), own_pid=99)
    o._duck_later = None
    first = o._duck_down()
    o._duck_later = asyncio.create_task(o._duck_up(first, after=0.05))
    second = o._duck_down()                                        # he talks again before it came back
    await asyncio.sleep(0.1)
    assert abs(apps["youtube"].SimpleAudioVolume.v - 0.16) < 1e-9  # still down
    await o._duck_up(second, after=0.0)
    assert abs(apps["youtube"].SimpleAudioVolume.v - 0.8) < 1e-9
