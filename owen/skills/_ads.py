"""Ads before a YouTube video: notice them, wait, and press the player's own Skip button when it appears.

The player says by itself that an ad is running (the names of its parts, the same in every language),
so this needs no picture, no model and no mouse. An ad without a Skip button simply plays to its end."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

log = logging.getLogger(__name__)
CLASS_NAME, MATCH_SUBSTRING = 30012, 2
PLAYING, SKIP = "ad-showing", "ytp-skip-ad-button"
EVERY = 0.7                                       # seconds between looks
GRACE = 10.0                                      # a page that is still loading shows its ad late
BETWEEN = 4.0                                     # the second ad of two starts a moment after the first
LONGEST = 180.0


def _find(hwnd: int, part: str) -> Any:
    """The first element in the window whose class contains `part`, or None."""
    from owen.skills import screen
    try:
        auto, _ = screen._uia()
        el = auto.ElementFromHandle(hwnd).FindFirst(4, auto.CreatePropertyConditionEx(CLASS_NAME, part, MATCH_SUBSTRING))
        return el or None                         # a null COM pointer is falsy
    except Exception as e:  # noqa: BLE001 - window closed, older Windows...
        log.debug("ad check: %s", type(e).__name__)
        return None


def showing(hwnd: int) -> bool:
    return bool(hwnd) and _find(hwnd, PLAYING) is not None


def press_skip(hwnd: int) -> bool:
    """Press Skip if it is there now."""
    from owen.skills import screen
    el = _find(hwnd, SKIP)
    try:
        if el is None or el.CurrentIsOffscreen:
            return False
        pattern = screen._pattern(el, screen.INVOKE_PATTERN_ID, "IUIAutomationInvokePattern")
        if pattern is None:
            return False
        pattern.Invoke()
        return True
    except Exception as e:  # noqa: BLE001 - it can vanish while we reach for it
        log.debug("skip button: %s", type(e).__name__)
        return False


def video_window() -> int:
    """The window with YouTube in it (a browser tab or the app), or 0."""
    from owen.skills import _input, _win
    front = int(_input.target_window() or 0)
    if front and "youtube" in _input.window_title(front).lower():
        return front
    found = _win.find_window("YouTube")
    return found[0] if found else 0


_watcher: threading.Thread | None = None
_lock = threading.Lock()
_again = threading.Event()                        # something new was started: begin counting again


def wait_out(window: Any, grace: float = GRACE, longest: float = LONGEST) -> str:
    """Stay with the player until its ads are over: 'none', 'skipped', 'ended' or 'still'."""
    start = quiet = time.monotonic()
    seen = pressed = False
    while time.monotonic() - start < longest:
        if _again.is_set():
            _again.clear()
            start = quiet = time.monotonic()
            seen = False
        hwnd = window()
        if hwnd and showing(hwnd):
            seen, quiet = True, time.monotonic()
            if press_skip(hwnd):
                pressed = True
                log.info("skipped an ad")
        elif time.monotonic() - quiet > (BETWEEN if seen else grace):
            return "skipped" if pressed else "ended" if seen else "none"
        time.sleep(EVERY)
    return "still"


def watch(window: Any = video_window, grace: float = GRACE) -> None:
    """Do that in the background; one watcher at a time."""
    global _watcher
    with _lock:
        if _watcher and _watcher.is_alive():
            _again.set()
            return
        _again.clear()
        _watcher = threading.Thread(target=wait_out, args=(window, grace), name="owen-ads", daemon=True)
        _watcher.start()


def skip_now() -> str:
    """The user said 'skip the ad'."""
    hwnd = video_window()
    if not hwnd or not showing(hwnd):
        return "I don't see an ad playing on YouTube right now, so there is nothing to skip."
    done = press_skip(hwnd)
    watch()                                       # often a second one follows
    return "Skipped." if done else "This ad can't be skipped yet. I'll press skip as soon as the button appears."
