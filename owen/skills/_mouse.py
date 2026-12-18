"""After Owen has used the mouse, put it out of the way: a random quiet spot, not on a button, link or video.

It only moves the mouse when it still lies where Owen left it, so it never takes it out of the user's hand."""
from __future__ import annotations

import ctypes
import logging
import random
import threading
import time
from ctypes import wintypes
from typing import Callable

from owen.skills import _input
from owen.skills._one_reader import one_reader

log = logging.getLogger(__name__)

# UI Automation control types that react when the mouse is over them.
REACTS = {50000, 50002, 50003, 50004, 50005, 50007, 50011, 50012, 50013, 50014, 50015, 50019, 50024, 50029, 50031, 50035}
EDGE = 60                 # stay away from the screen edges: hot corners, hidden taskbars
FAR = 180                 # and at least this far from what was clicked
TRIES = 14
MAX_SECONDS = 0.7
SETTLE = 0.35             # give the app a moment to take the click
OPENS = {50000, 50003, 50005, 50011, 50031}      # button, combo box, link, menu item, split button


def cursor() -> tuple[int, int]:
    p = wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def work_area(point: tuple[int, int]) -> tuple[int, int, int, int]:
    """The monitor the mouse is on, without the taskbar."""
    class Info(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]
    u = ctypes.windll.user32
    u.MonitorFromPoint.argtypes, u.MonitorFromPoint.restype = [wintypes.POINT, wintypes.DWORD], wintypes.HMONITOR
    u.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
    info = Info(cbSize=ctypes.sizeof(Info))
    u.GetMonitorInfoW(u.MonitorFromPoint(wintypes.POINT(*point), 2), ctypes.byref(info))
    r = info.rcWork
    return r.left, r.top, r.right, r.bottom


def choose(area: tuple[int, int, int, int], start: tuple[int, int], quiet: Callable[[int, int], bool],
           rng: random.Random | None = None) -> tuple[int, int] | None:
    """A random spot in the area where nothing reacts to the mouse. None when there is none (then don't move)."""
    rng = rng or random.Random()
    x1, y1, x2, y2 = area
    end = time.monotonic() + MAX_SECONDS
    for _ in range(TRIES):
        x, y = rng.randint(x1 + EDGE, max(x1 + EDGE, x2 - EDGE)), rng.randint(y1 + EDGE, max(y1 + EDGE, y2 - EDGE))
        if abs(x - start[0]) + abs(y - start[1]) >= FAR and quiet(x, y):
            return x, y
        if time.monotonic() > end:
            break
    return None


Rect = tuple[int, int, int, int]


def _inside(r: Rect, x: int, y: int) -> bool:
    return r[0] <= x < r[2] and r[1] <= y < r[3]


class _Look:
    """What reacts to the mouse, read in one go from the window that would really get the click. (Asking Windows what lies
    under a point names the invisible full-screen window of a desktop widget program instead.)"""

    def __init__(self) -> None:
        self._known: dict[int, tuple[list[Rect], list[Rect], list[Rect]]] = {}

    @one_reader
    def _read(self, hwnd: int) -> tuple[list[Rect], list[Rect], list[Rect]]:
        """(things that react, video players, opened menus and lists) of a window."""
        if hwnd in self._known:
            return self._known[hwnd]
        reacts: list[Rect] = []
        players: list[Rect] = []
        opened: list[Rect] = []
        self._known[hwnd] = reacts, players, opened
        try:
            from owen.skills import screen
            auto, _ = screen._uia()
            req = auto.CreateCacheRequest()
            for pid in (30001, 30003, 30012, 30070):      # place, type, class, expanded or not
                req.AddProperty(pid)
            found = auto.ElementFromHandle(hwnd).FindAllBuildCache(4, auto.CreatePropertyCondition(30022, False), req)
            for i in range(min(found.Length, 5000)):
                el = found.GetElement(i)
                r, kind = el.CachedBoundingRectangle, int(el.CachedControlType)
                rect = r.left, r.top, r.right, r.bottom
                cls = (el.CachedClassName or "").lower()
                if "player" in cls or "video" in cls:
                    players.append(rect)
                elif kind in REACTS:
                    reacts.append(rect)
                    if kind in OPENS and el.GetCachedPropertyValue(30070) == 1:
                        opened.append(rect)
        except Exception as e:  # noqa: BLE001 - some apps tell nothing; any spot will do then
            log.debug("window not readable: %s", type(e).__name__)
        return self._known[hwnd]

    def quiet(self, x: int, y: int) -> bool:
        reacts, players, _ = self._read(_input.window_at(x, y))
        return not any(_inside(r, x, y) for r in reacts + players)

    def no_button(self, x: int, y: int) -> bool:
        """Second best, for a full-screen video: on the picture, but off its buttons."""
        return not any(_inside(r, x, y) for r in self._read(_input.window_at(x, y))[0])

    def open_menu(self, x: int, y: int) -> bool:
        """The thing under the mouse is an opened menu or list; some close when the mouse leaves."""
        return any(_inside(r, x, y) for r in self._read(_input.window_at(x, y))[2])


def _magnified() -> bool:
    return bool(ctypes.windll.user32.FindWindowW("MagUIClass", None))     # the zoomed view follows the mouse


def rest() -> tuple[int, int] | None:
    """Move the mouse to a quiet spot. Returns where, or None when it was left alone."""
    put = _input.last_put
    if put is None:
        return None
    _input.last_put = None
    if _magnified():
        return None
    look = _Look()
    if look.open_menu(*put):
        return None
    area = work_area(put)
    spot = choose(area, put, look.quiet) or choose(area, put, look.no_button)
    if spot is None:
        return None
    with _input.mouse_lock:
        x, y = cursor()
        if _input.last_put is not None or abs(x - put[0]) > 3 or abs(y - put[1]) > 3:
            return None                           # Owen is clicking again, or the user took the mouse
        ctypes.windll.user32.SetCursorPos(*spot)
    log.info("mouse put aside")
    return spot


def rest_soon() -> None:
    """Called after every tool: does nothing unless Owen used the mouse. Never makes the user wait."""
    if _input.last_put is None:
        return

    def work() -> None:
        time.sleep(SETTLE)
        try:
            rest()
        except Exception as e:  # noqa: BLE001 - a nicety
            log.debug("mouse not moved: %s", type(e).__name__)
    threading.Thread(target=work, name="owen-mouse", daemon=True).start()
