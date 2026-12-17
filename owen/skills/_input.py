"""Keyboard and mouse input via Win32 SendInput (no extra dependency). Used as the human-like fallback."""
from __future__ import annotations

import ctypes
import math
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


def _usable(hwnd: int) -> bool:
    u = ctypes.windll.user32
    return bool(hwnd) and bool(u.IsWindowVisible(hwnd)) and bool(window_title(hwnd)) \
        and not is_own_window(hwnd) and not is_console(hwnd) and not is_shell_search(hwnd)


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
    ctypes.windll.user32.SetCursorPos(int(x), int(y))
    time.sleep(0.08)
    if right:
        return _send(_mouse(MOUSEEVENTF_RIGHTDOWN), _mouse(MOUSEEVENTF_RIGHTUP))
    ok = _send(_mouse(MOUSEEVENTF_LEFTDOWN), _mouse(MOUSEEVENTF_LEFTUP))
    if double:
        time.sleep(0.05)
        ok = _send(_mouse(MOUSEEVENTF_LEFTDOWN), _mouse(MOUSEEVENTF_LEFTUP)) and ok
    return ok


def move_to(x: int, y: int) -> None:
    ctypes.windll.user32.SetCursorPos(int(x), int(y))
