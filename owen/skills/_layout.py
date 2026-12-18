"""Where windows sit: a half, a quarter, the whole screen, minimized; two to four apps side by side; swapping places.

Placed exactly on the screen's work area (without the taskbar) with SetWindowPos, so it is the same every time and needs no
keys or mouse. Windows 10/11 windows have an invisible border; it is measured and added, so neighbours touch."""
from __future__ import annotations

import ctypes
import re
from ctypes import wintypes

# (left, top, width, height) as parts of the work area
SPOTS: dict[str, tuple[float, float, float, float]] = {
    "left": (0, 0, .5, 1), "right": (.5, 0, .5, 1), "top": (0, 0, 1, .5), "bottom": (0, .5, 1, .5),
    "top-left": (0, 0, .5, .5), "top-right": (.5, 0, .5, .5), "bottom-left": (0, .5, .5, .5), "bottom-right": (.5, .5, .5, .5),
    "center": (.15, .1, .7, .8), "full": (0, 0, 1, 1),
}
LAYOUTS = {1: ["full"], 2: ["left", "right"], 3: ["left", "top-right", "bottom-right"],
           4: ["top-left", "top-right", "bottom-left", "bottom-right"]}
SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE = 3, 6, 9


def spot(words: str) -> str | None:
    """"upper left corner", "left top", "the right half", "middle" -> a key of SPOTS."""
    w = words.lower().replace("upper", "top").replace("lower", "bottom").replace("buttom", "bottom")
    w = re.sub(r"\b(the|of|screen|side|half|corner|part|quarter|position|hand|to|on|at|in)\b", " ", w)
    parts = set(re.findall(r"[a-z]+", w))
    if parts & {"middle", "center", "centre"}:
        return "center"
    if parts & {"full", "whole", "fullscreen", "maximized", "maximize", "big"}:
        return "full"
    v = "top" if "top" in parts else "bottom" if "bottom" in parts else ""
    h = "left" if "left" in parts else "right" if "right" in parts else ""
    key = f"{v}-{h}" if v and h else v or h
    return key or None


class Rect(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def _u():  # noqa: ANN202
    return ctypes.windll.user32


def work_area(hwnd: int) -> tuple[int, int, int, int]:
    """The screen this window is on, without the taskbar: left, top, right, bottom."""
    class Info(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", Rect), ("work", Rect), ("flags", wintypes.DWORD)]
    u = _u()
    u.MonitorFromWindow.restype = wintypes.HANDLE
    mon = u.MonitorFromWindow(wintypes.HWND(hwnd), 2)                  # the nearest one
    info = Info()
    info.size = ctypes.sizeof(Info)
    u.GetMonitorInfoW(mon, ctypes.byref(info))
    r = info.work
    return r.left, r.top, r.right, r.bottom


def _rects(hwnd: int) -> tuple[Rect, Rect]:
    """(window rect, what is visible of it): they differ by the invisible border."""
    outer, seen = Rect(), Rect()
    _u().GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(outer))
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(seen), ctypes.sizeof(seen)):
        seen = outer
    return outer, seen


def visible_rect(hwnd: int) -> tuple[int, int, int, int]:
    _, r = _rects(hwnd)
    return r.left, r.top, r.right, r.bottom


def move(hwnd: int, left: int, top: int, right: int, bottom: int) -> bool:
    """Show the window exactly over this area."""
    u = _u()
    if u.IsIconic(hwnd) or u.IsZoomed(hwnd):
        u.ShowWindow(hwnd, SW_RESTORE)
    outer, seen = _rects(hwnd)
    l, t = seen.left - outer.left, seen.top - outer.top
    r, b = outer.right - seen.right, outer.bottom - seen.bottom
    ok = u.SetWindowPos(wintypes.HWND(hwnd), None, left - l, top - t, right - left + l + r, bottom - top + t + b, 0x0004 | 0x0040)
    return bool(ok)


def place(hwnd: int, where: str) -> bool:
    if where == "full":
        return show(hwnd, "maximize")
    x, y, w, h = SPOTS[where]
    L, T, R, B = work_area(hwnd)
    W, H = R - L, B - T
    return move(hwnd, L + round(x * W), T + round(y * H), L + round((x + w) * W), T + round((y + h) * H))


def show(hwnd: int, how: str) -> bool:
    _u().ShowWindow(hwnd, {"maximize": SW_MAXIMIZE, "minimize": SW_MINIMIZE, "restore": SW_RESTORE}[how])
    return True


def where_is(hwnd: int) -> str:
    """Which spot the window fills most: for swapping and for saying where things are."""
    u = _u()
    if u.IsIconic(hwnd):
        return "minimized"
    if u.IsZoomed(hwnd):
        return "full"
    L, T, R, B = work_area(hwnd)
    l, t, r, b = visible_rect(hwnd)
    best, most = "center", 0.0
    for name, (x, y, w, h) in SPOTS.items():
        sl, st, sr, sb = L + x * (R - L), T + y * (B - T), L + (x + w) * (R - L), T + (y + h) * (B - T)
        both = max(0, min(r, sr) - max(l, sl)) * max(0, min(b, sb) - max(t, st))
        fit = both / ((sr - sl) * (sb - st) + (r - l) * (b - t) - both + 1e-9)   # overlap over union
        if fit > most:
            best, most = name, fit
    return best if most > 0.6 else "center"


def swap(a: int, b: int) -> None:
    """Each window takes the other's place (and size)."""
    ra, rb = where_is(a), where_is(b)
    boxes = {h: (r, visible_rect(h)) for h, r in ((a, ra), (b, rb))}
    for h, other in ((a, b), (b, a)):
        r, box = boxes[other]
        if r == "full":
            show(h, "maximize")
        else:
            move(h, *box)


def arrange(hwnds: list[int], spots: list[str] | None = None) -> list[str]:
    """Up to four windows next to each other, in the order given; returns where each went."""
    spots = spots or LAYOUTS[min(len(hwnds), 4)]
    for h, s in zip(hwnds, spots):
        place(h, s)
    return spots[:len(hwnds)]


def resizable(hwnd: int) -> bool:
    """A normal app window, not a fixed-size widget (a floating island, a dialog)."""
    u = _u()
    u.GetWindowLongW.restype = ctypes.c_long
    return bool(u.GetWindowLongW(wintypes.HWND(hwnd), -16) & 0x00040000)       # WS_THICKFRAME
