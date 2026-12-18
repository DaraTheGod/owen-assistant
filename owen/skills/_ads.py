"""YouTube ads, before a video and in the middle of it: notice them and press the player's own Skip button.

The player says by itself that an ad is running (the names of its parts, the same in every language), so this needs no
picture, no model and no mouse. While a YouTube window is open a guard keeps looking at the player; that costs next to
nothing, because it holds on to the player instead of searching the page. An ad without a Skip button plays to its end."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable
from owen.skills._one_reader import one_reader

log = logging.getLogger(__name__)
CLASS_NAME, AUTOMATION_ID, MATCH_SUBSTRING = 30012, 30011, 2
PLAYING = "ad-showing"
SKIP = ("skip-ad-button", "ad-skip-button")       # the player has used both names
BANNER = "ytp-ad-overlay-close-button"            # an ad lying over the picture
EVERY = 0.6                                       # seconds between looks at the player
IDLE = 3.0                                        # ... while no YouTube window is open

_held = threading.local()                         # each thread holds its own player: (window, element)


@one_reader
def _find(root: Any, prop: int, value: str) -> Any:
    from owen.skills import screen
    auto, _ = _held.__dict__.get("uia") or _held.__dict__.setdefault("uia", screen._uia())
    cond = (auto.CreatePropertyConditionEx(prop, value, MATCH_SUBSTRING) if prop == CLASS_NAME
            else auto.CreatePropertyCondition(prop, value))
    el = auto.ElementFromHandle(root) if isinstance(root, int) else root
    return el.FindFirst(4, cond) or None          # a null COM pointer is falsy


def player(hwnd: int) -> Any:
    """The video player in this window, or None."""
    kept = getattr(_held, "player", None)
    if kept and kept[0] == hwnd:
        try:
            if "html5-video-player" in (kept[1].CurrentClassName or ""):
                return kept[1]
        except Exception:  # noqa: BLE001 - that page is gone
            pass
    _held.player = None
    try:
        el = _find(hwnd, AUTOMATION_ID, "movie_player")
    except Exception as e:  # noqa: BLE001 - window closed, older Windows...
        log.debug("player: %s", type(e).__name__)
        return None
    if el is not None:
        _held.player = (hwnd, el)
    return el


def showing(hwnd: int) -> bool:
    """Is an ad playing instead of the video right now?"""
    el = player(hwnd) if hwnd else None
    try:
        return el is not None and PLAYING in (el.CurrentClassName or "").split()
    except Exception:  # noqa: BLE001
        return False


def _press(hwnd: int, *names: str) -> bool:
    from owen.skills import screen
    el = player(hwnd)
    if el is None:
        return False
    for name in names:
        try:
            b = _find(el, CLASS_NAME, name)
            if b is None or b.CurrentIsOffscreen:
                continue
            p = screen._pattern(b, screen.INVOKE_PATTERN_ID, "IUIAutomationInvokePattern")
            if p is not None:
                p.Invoke()
                return True
        except Exception as e:  # noqa: BLE001 - it can vanish while we reach for it
            log.debug("skip button: %s", type(e).__name__)
    return False


def press_skip(hwnd: int) -> bool:
    """Press Skip if it is there now."""
    return _press(hwnd, *SKIP)


def close_banner(hwnd: int) -> bool:
    return _press(hwnd, BANNER)


def video_window() -> int:
    """The window with YouTube in it (a browser tab or the app), or 0. With more than one, the one showing an ad
    (2026-12-18: the app and a Chrome tab were both open; the ad played in the one that wasn't watched)."""
    from owen.skills import _input, _win
    front = int(_input.target_window() or 0)
    wins = [front] if front and "youtube" in _input.window_title(front).lower() else []
    found = [(h, t) for h, t in _win.windows()
             if "youtube" in _win.page_title(t) and not t.lower().endswith(_win.SKIP_MARKS) and h not in wins]
    found.sort(key=lambda w: not _win.is_browser_tab(w[1]))      # the same order as find_window
    wins += [h for h, _ in found]
    if len(wins) > 1:
        for h in wins:
            try:
                if showing(h):
                    return h
            except Exception:  # noqa: BLE001 - a window that is closing
                continue
    return wins[0] if wins else 0


_guard: threading.Thread | None = None
_lock = threading.Lock()


def guard(window: Callable[[], int] = video_window, stop: Callable[[], bool] = lambda: False) -> None:
    """For as long as Owen runs: skip every ad in an open YouTube window, whoever started the video."""
    ad, looks, hwnd, pressed_at = False, 0, 0, float("-inf")
    while not stop():
        if looks % 5 == 0 or not hwnd:            # which window: not needed at every look
            hwnd = window()
        looks += 1
        if not hwnd or player(hwnd) is None:
            time.sleep(IDLE)
            continue
        now = showing(hwnd)
        if now != ad:
            ad = now
            log.info("an ad started; skipping it as soon as it lets me" if ad else "the ad is over")
        if ad and time.monotonic() - pressed_at > 1.5 and press_skip(hwnd):
            pressed_at = time.monotonic()
            log.info("pressed skip")
        elif not ad and looks % 8 == 0 and close_banner(hwnd):
            log.info("closed an ad over the video")
        time.sleep(EVERY)


def _forever() -> None:
    while True:
        try:
            guard()
        except Exception:  # noqa: BLE001 - never leave the ads alone because of one bad moment
            log.exception("ad guard")
            _held.__dict__.clear()
            time.sleep(IDLE)


def watch() -> None:
    """Make sure the guard is there."""
    global _guard
    with _lock:
        if _guard is None or not _guard.is_alive():
            _guard = threading.Thread(target=_forever, name="owen-ads", daemon=True)
            _guard.start()


def skip_now() -> str:
    """The user said 'skip the ad'."""
    hwnd = video_window()
    if not hwnd or not showing(hwnd):
        return "I don't see an ad playing on YouTube right now, so there is nothing to skip."
    watch()
    return "Skipped." if press_skip(hwnd) else "This ad can't be skipped yet. I'll press skip as soon as the button appears."