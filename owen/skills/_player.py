"""What is playing on the laptop, in any app or website: asked from Windows itself (the same list as its media popup).

Pausing names the player, so it never starts the wrong one the way a play/pause key can. Every function blocks for a
moment and must run outside the asyncio loop (`asyncio.to_thread`)."""
from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

log = logging.getLogger(__name__)
PLAYING = 4


async def _sessions() -> list[Any]:
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
    return list((await Manager.request_async()).get_sessions())


def _is_playing(session: Any) -> bool:
    info = session.get_playback_info()
    return info is not None and int(info.playback_status) == PLAYING


def _run(job: Callable[[], Any], default: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:                                         # called on the main loop: it needs a thread of its own
        with ThreadPoolExecutor(1) as pool:
            return pool.submit(_run, job, default).result()
    try:
        return asyncio.run(asyncio.wait_for(job(), 2))
    except Exception as e:  # noqa: BLE001 - sound is a nicety: never break listening over it
        log.info("media players unavailable: %s", type(e).__name__)
        return default


def playing() -> list[str]:
    """Names of the players that are playing now."""
    async def job() -> list[str]:
        return [s.source_app_user_model_id for s in await _sessions() if _is_playing(s)]
    return _run(job, [])


def now_playing() -> str:
    """"'End of Beginning' by Djo (Spotify)", or "" when nothing plays."""
    async def job() -> str:
        for s in await _sessions():
            if _is_playing(s):
                app = s.source_app_user_model_id.split("!")[-1].removesuffix(".exe")
                try:
                    p = await s.try_get_media_properties_async()
                    return f"{p.title!r}" + (f" by {p.artist}" if p.artist else "") + f" ({app})"
                except Exception:  # noqa: BLE001 - the player doesn't say what
                    return f"something in {app}"
        return ""
    return _run(job, "")


def pause() -> list[str]:
    """Pause everything that plays; returns who was paused."""
    async def job() -> list[str]:
        done = []
        for s in await _sessions():
            if _is_playing(s) and await s.try_pause_async():
                done.append(s.source_app_user_model_id)
        return done
    return _run(job, [])


def resume(names: list[str]) -> bool:
    """Let them go on, unless something else is playing by now."""
    async def job() -> bool:
        now = await _sessions()
        if any(_is_playing(s) for s in now):
            return False
        ok = False
        for s in now:
            if s.source_app_user_model_id in names:
                ok = await s.try_play_async() or ok
        return ok
    return _run(job, False)


def control(action: str) -> bool:
    """play, pause, stop, next or previous on the player in use. False when there is none: use the media key then."""
    async def job() -> bool:
        now = await _sessions()
        if not now:
            return False
        s = next((s for s in now if _is_playing(s)), now[0])
        if action in ("pause", "stop"):
            return all([await x.try_pause_async() for x in now if _is_playing(x)])
        if action == "next":
            return await s.try_skip_next_async()
        if action == "previous":
            return await s.try_skip_previous_async()
        return _is_playing(s) or await s.try_play_async()
    return _run(job, False)


class Hush:
    """Quiet while Owen listens, and the music back afterwards."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.paused: list[str] = []

    def quiet(self) -> None:
        if self.enabled and (who := pause()):
            log.info("paused while you talk: %s", ", ".join(who))
            self.paused = list(dict.fromkeys(self.paused + who))

    def back(self) -> bool:
        """True when something plays again because of this."""
        who, self.paused = self.paused, []
        if not who:
            return False
        ok = resume(who)
        log.info("sound back on" if ok else "left the player as it is")
        return ok

    def forget(self) -> None:
        """The user decided about the sound themselves (pause, stop, another song)."""
        self.paused = []
