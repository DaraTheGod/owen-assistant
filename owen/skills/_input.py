"""Keyboard and mouse input via Win32 SendInput (no extra dependency). Used as the human-like fallback."""
from __future__ import annotations

import ctypes
import math
import threading
import time
from ctypes import wintypes

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
WHEEL_DELTA = 120

VK = {
    "volume_up": 0xAF, "volume_down": 0xAE, "volume_mute": 0xAD,
    "play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2,
    "win": 0x5B, "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08,
    "delete": 0x2E, "page_up": 0x21, "page_down": 0x22, "home": 0x24, "end": 0x23,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12,
    "/": 0xBF, ",": 0xBC, ".": 0xBE, "-": 0xBD, "=": 0xBB, ";": 0xBA, "[": 0xDB, "]": 0xDD, "`": 0xC0,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}
ALIASES = {"escape": "esc", "return": "enter", "spacebar": "space", "page down": "page_down",
           "page up": "page_up", "pagedown": "page_down", "pageup": "page_up", "control": "ctrl",
           "arrow up": "up", "arrow down": "down", "arrow left": "left", "arrow right": "right",
           "up arrow": "up", "down arrow": "down", "left arrow": "left", "right arrow": "right",
           "windows": "win", "back space": "backspace", "del": "delete"}


def vk_for(name: str) -> int | None:
    """Virtual-key code for a key name like 'enter', 'page down', 'f5' or a single letter/digit."""
    k = name.strip().lower()
    k = ALIASES.get(k, k).replace(" ", "_")
    if k in VK:
        return VK[k]
    if len(k) == 1 and k.isalnum():
        return ord(k.upper())
    return None

ULONG_PTR = ctypes.c_size_t

last_put: tuple[int, int] | None = None     # where Owen left the mouse after using it (see _mouse.rest)
mouse_lock = threading.RLock()


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def make_dpi_aware() -> None:
    """Make screen coordinates real pixels (UIA rects and SetCursorPos must agree on a scaled display)."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)   # per-monitor; fails harmlessly if already set
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass


try:
    make_dpi_aware()
except Exception:  # noqa: BLE001  (non-Windows test runs)
    pass


def _send(*events: INPUT) -> bool:
    """True if Windows accepted every event (False = blocked, e.g. the window runs as admin)."""
    arr = (INPUT * len(events))(*events)
    sent = ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
    return sent == len(events)


# ---------------------------------------------------------------- windows
CONSOLE_CLASSES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PseudoConsoleWindow"}
GW_HWNDNEXT = 2
SW_RESTORE = 9


def window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def is_own_window(hwnd: int) -> bool:
    import os
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


def is_console(hwnd: int) -> bool:
    return window_class(hwnd) in CONSOLE_CLASSES


SHELL_PROCESSES = {"searchhost.exe", "searchapp.exe", "startmenuexperiencehost.exe",
                   "shellexperiencehost.exe", "searchui.exe"}


def process_name(hwnd: int) -> str:
    try:
        import psutil
        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return psutil.Process(pid.value).name().lower()
    except Exception:  # noqa: BLE001
        return ""


def is_shell_search(hwnd: int) -> bool:
    """True when hwnd is the Windows Start menu / search panel (never type app searches there)."""
    if not hwnd:
        return False
    if process_name(hwnd) in SHELL_PROCESSES:
        return True
    return window_class(hwnd) == "Windows.UI.Core.CoreWindow" and \
        window_title(hwnd).strip().lower() in {"search", "start"}


def close_shell_search() -> bool:
    """If the Start menu / Windows search is in front, close it. Returns True if it was."""
    if is_shell_search(foreground()):
        tap("esc")
        time.sleep(0.15)
        return True
    return False


def pid_of(hwnd: int) -> int:
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return pid.value


def same_app(h: int, hwnd: int) -> bool:
    """Is h a window (menu, dialog, dropdown) of the app that owns hwnd? The taskbar and desktop share a process
    with File Explorer but are not part of its windows."""
    if h == hwnd:
        return True
    if pid_of(h) != pid_of(hwnd):
        return False
    buf = ctypes.create_unicode_buffer(64)
    ctypes.windll.user32.GetClassNameW(wintypes.HWND(h), buf, 64)
    return buf.value not in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW")


def is_widget(hwnd: int) -> bool:
    """A floating extra (dynamic island, desktop gadget, on-screen meter), not an app the user works in:
    always on top, no title bar, and either a tool window or small."""
    u = ctypes.windll.user32
    style, ex = u.GetWindowLongW(wintypes.HWND(hwnd), -16), u.GetWindowLongW(wintypes.HWND(hwnd), -20)
    if not ex & 0x8 or (style & 0xC00000) == 0xC00000:        # not topmost, or has a caption
        return False
    r = wintypes.RECT()
    u.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    small = (r.right - r.left) * (r.bottom - r.top) < 0.4 * u.GetSystemMetrics(0) * u.GetSystemMetrics(1)
    return bool(ex & 0x80) or small


def window_at(x: int, y: int) -> int:
    """The top-level window that would really receive a click at this screen point."""
    u = ctypes.windll.user32
    u.WindowFromPoint.argtypes = [wintypes.POINT]
    u.WindowFromPoint.restype = wintypes.HWND
    u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    u.GetAncestor.restype = wintypes.HWND
    h = u.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    return int(u.GetAncestor(h, 2) or 0) if h else 0


def clear_point(hwnd: int, point: tuple[int, int],
                rect: tuple[int, int, int, int] | None = None) -> tuple[tuple[int, int] | None, str]:
    """Where to click so that it reaches hwnd's app: the point itself, else the nearest uncovered spot inside
    rect. (None, name of what is in the way) when it is completely covered."""
    def free(x: int, y: int) -> bool:
        top = window_at(x, y)
        return not top or same_app(top, hwnd)
    if free(*point):
        return point, ""
    top = window_at(*point)
    name = window_title(top)[:40] or process_name(top) or "another window"
    if rect:
        x1, y1, x2, y2 = rect
        w, h = x2 - x1, y2 - y1
        spots = [(x1 + round(w * fx), y1 + round(h * fy))
                 for fx in (0.04, 0.12, 0.25, 0.4, 0.5, 0.6, 0.75, 0.88, 0.96) for fy in (0.5, 0.25, 0.8)]
        spots.sort(key=lambda p: abs(p[0] - point[0]) + abs(p[1] - point[1]))
        for s in spots:
            if free(*s):
                return s, name
    return None, name


def _usable(hwnd: int) -> bool:
    u = ctypes.windll.user32
    return bool(hwnd) and bool(u.IsWindowVisible(hwnd)) and bool(window_title(hwnd)) \
        and not is_own_window(hwnd) and not is_console(hwnd) and not is_shell_search(hwnd) \
        and not is_widget(hwnd)


def target_window() -> int:
    """The app the user means: the foreground window, unless that is Owen itself or the terminal
    Owen runs in - then the next real window below it."""
    u = ctypes.windll.user32
    u.GetForegroundWindow.restype = wintypes.HWND
    u.GetWindow.restype = wintypes.HWND
    u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    fg = foreground()
    if _usable(fg):
        return fg
    h = fg or u.GetTopWindow(None)
    for _ in range(500):
        h = u.GetWindow(h, GW_HWNDNEXT)
        if not h:
            break
        if _usable(h) and not u.IsIconic(h):
            return h
    return fg


def foreground() -> int:
    u = ctypes.windll.user32
    u.GetForegroundWindow.restype = wintypes.HWND
    return int(u.GetForegroundWindow() or 0)


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT)]


def has_caret(hwnd: int = 0) -> bool:
    """Does the window (default: the one in front) show a text cursor? Editors do; a web page being read doesn't."""
    hwnd = hwnd or foreground()
    info = _GUITHREADINFO(cbSize=ctypes.sizeof(_GUITHREADINFO))
    tid = ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), None)
    return bool(tid and ctypes.windll.user32.GetGUIThreadInfo(tid, ctypes.byref(info)) and info.hwndCaret)


def focus_window(hwnd: int) -> bool:
    """Bring hwnd to the front so clicks and typing land in it."""
    u = ctypes.windll.user32
    if not hwnd:
        return False
    hwnd = int(hwnd)
    if foreground() == hwnd:
        return True
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, SW_RESTORE)
    tap("alt")   # Windows only lets the process that got the last input steal focus
    u.SetForegroundWindow(hwnd)
    time.sleep(0.15)
    if foreground() == hwnd:
        return True
    me = ctypes.windll.kernel32.GetCurrentThreadId()
    fg_thread = u.GetWindowThreadProcessId(foreground(), None)
    u.AttachThreadInput(me, fg_thread, True)
    try:
        u.BringWindowToTop(hwnd)
        u.SetForegroundWindow(hwnd)
    finally:
        u.AttachThreadInput(me, fg_thread, False)
    time.sleep(0.15)
    return foreground() == hwnd


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    return INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(vk, scan, flags, 0, 0)))


def _mouse(flags: int, data: int = 0) -> INPUT:
    return INPUT(INPUT_MOUSE, _U(mi=MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)))


def _mouse_to(x: float, y: float) -> INPUT:
    """A real mouse move to a screen point (absolute over all screens)."""
    m = ctypes.windll.user32.GetSystemMetrics
    left, top, w, h = m(76), m(77), max(2, m(78)), max(2, m(79))
    nx, ny = round((x - left) * 65535 / (w - 1)), round((y - top) * 65535 / (h - 1))
    return INPUT(INPUT_MOUSE, _U(mi=MOUSEINPUT(nx, ny, 0, 0x0001 | 0x8000 | 0x4000, 0, 0)))   # MOVE | ABSOLUTE | VIRTUALDESK


def _vk(name_or_vk: str | int) -> int:
    if isinstance(name_or_vk, int):
        return name_or_vk
    vk = vk_for(name_or_vk)
    if vk is None:
        raise KeyError(name_or_vk)
    return vk


def tap(name_or_vk: str | int, times: int = 1) -> bool:
    vk = _vk(name_or_vk)
    ok = True
    for _ in range(max(1, times)):
        ok = _send(_key(vk), _key(vk, flags=KEYEVENTF_KEYUP)) and ok
    return ok


def type_text(text: str, delay: float = 0.01) -> bool:
    ok = True
    for ch in text:
        if ch == "\n":
            ok = tap("enter") and ok
            continue
        units = ch.encode("utf-16-le")   # emoji etc. need two UTF-16 units
        for i in range(0, len(units), 2):
            code = int.from_bytes(units[i:i + 2], "little")
            ok = _send(_key(scan=code, flags=KEYEVENTF_UNICODE),
                       _key(scan=code, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)) and ok
        time.sleep(delay)
    return ok


def hotkey(*keys: str | int) -> bool:
    """Press keys together, e.g. hotkey('ctrl', 'f')."""
    vks = [_vk(k) for k in keys]
    return _send(*[_key(v) for v in vks], *[_key(v, flags=KEYEVENTF_KEYUP) for v in reversed(vks)])


def wheel(clicks: int) -> bool:
    """Scroll the window under the mouse. Positive = up, negative = down."""
    return _send(_mouse(MOUSEEVENTF_WHEEL, int(clicks) * WHEEL_DELTA))


def ctrl_wheel(clicks: int) -> bool:
    """One notch of the wheel with Ctrl held: zooms browsers, Office, PDF viewers and pictures."""
    ctrl = _vk("ctrl")
    return _send(_key(ctrl), _mouse(MOUSEEVENTF_WHEEL, int(clicks) * WHEEL_DELTA), _key(ctrl, flags=KEYEVENTF_KEYUP))


def centre_of(hwnd: int) -> tuple[int, int]:
    r = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    return (r.left + r.right) // 2, (r.top + r.bottom) // 2


def smooth_steps(clicks: int, step: int = 24) -> list[int]:
    """Split `clicks` notches into small wheel deltas with an ease-in-out curve: slow, fast, slow.
    The parts add up to exactly clicks * WHEEL_DELTA."""
    total = int(clicks) * WHEEL_DELTA
    n = max(4, abs(total) // step)
    weights = [math.sin(math.pi * (i + 0.5) / n) for i in range(n)]
    s = sum(weights)
    out, done = [], 0
    for i, w in enumerate(weights):
        target = round(total * sum(weights[: i + 1]) / s)
        out.append(target - done)
        done = target
    return [d for d in out if d]


def smooth_wheel(clicks: int, seconds: float | None = None) -> bool:
    """Scroll like a trackpad: many small steps over a short time instead of one jump."""
    steps = smooth_steps(clicks)
    if not steps:
        return True
    secs = seconds if seconds is not None else min(1.2, 0.25 + 0.05 * abs(clicks))
    pause = secs / len(steps)
    ok = True
    for d in steps:
        ok = _send(_mouse(MOUSEEVENTF_WHEEL, d)) and ok
        time.sleep(pause)
    return ok


def click_at(x: int, y: int, double: bool = False, right: bool = False) -> bool:
    """Move the mouse to screen pixel (x, y) and click (twice if double)."""
    global last_put
    with mouse_lock:
        ctypes.windll.user32.SetCursorPos(int(x), int(y))
        last_put = int(x), int(y)
        time.sleep(0.08)
        if right:
            return _send(_mouse(MOUSEEVENTF_RIGHTDOWN), _mouse(MOUSEEVENTF_RIGHTUP))
        ok = _send(_mouse(MOUSEEVENTF_LEFTDOWN), _mouse(MOUSEEVENTF_LEFTUP))
        if double:
            time.sleep(0.05)
            ok = _send(_mouse(MOUSEEVENTF_LEFTDOWN), _mouse(MOUSEEVENTF_LEFTUP)) and ok
        return ok


def drag(x1: int, y1: int, x2: int, y2: int, hold: str = "") -> bool:
    """Press at one point, glide to the other, release (sliders, moving and selecting things)."""
    return drag_path([(x1, y1), (x2, y2)], hold)


HOLD_KEYS = {"shift": 0x10, "ctrl": 0x11, "alt": 0x12}


def drag_path(points: list[tuple[float, float]], hold: str = "") -> bool:
    """Press at the first point, glide through the others in order, release: also free-hand lines and curves.
    `hold` (shift / ctrl / alt) is held down meanwhile: in most drawing apps shift makes circles round and lines straight."""
    global last_put
    u = ctypes.windll.user32
    key = HOLD_KEYS.get(hold.lower().strip()) if hold else None
    with mouse_lock:
        x0, y0 = points[0]
        u.SetCursorPos(int(x0), int(y0))
        time.sleep(0.1)
        if key:
            u.keybd_event(key, 0, 0, 0)
        ok = _send(_mouse(MOUSEEVENTF_LEFTDOWN))
        try:
            for (xa, ya), (xb, yb) in zip(points, points[1:]):
                steps = max(4, min(40, int(((xb - xa) ** 2 + (yb - ya) ** 2) ** 0.5 / 8)))   # every ~8 px: no gaps
                for i in range(1, steps + 1):
                    time.sleep(0.008)       # real mouse moves: brushes ignore a cursor that is only put somewhere
                    _send(_mouse_to(xa + (xb - xa) * i / steps, ya + (yb - ya) * i / steps))
            time.sleep(0.1)
        finally:
            ok = _send(_mouse(MOUSEEVENTF_LEFTUP)) and ok
            if key:
                u.keybd_event(key, 0, 2, 0)
            last_put = int(points[-1][0]), int(points[-1][1])
        return ok


def move_to(x: int, y: int) -> None:
    """Point at something (to scroll there, or because hovering is the goal): the mouse then stays."""
    global last_put
    with mouse_lock:
        ctypes.windll.user32.SetCursorPos(int(x), int(y))
        last_put = None
