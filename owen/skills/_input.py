"""Keyboard and mouse input via Win32 SendInput (no extra dependency). Used as the human-like fallback."""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_WHEEL = 0x0800
WHEEL_DELTA = 120

VK = {
    "volume_up": 0xAF, "volume_down": 0xAE, "volume_mute": 0xAD,
    "play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2,
    "win": 0x5B, "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08,
    "delete": 0x2E, "page_up": 0x21, "page_down": 0x22, "home": 0x24, "end": 0x23,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12,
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


def _send(*events: INPUT) -> None:
    arr = (INPUT * len(events))(*events)
    ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))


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


def tap(name_or_vk: str | int, times: int = 1) -> None:
    vk = _vk(name_or_vk)
    for _ in range(max(1, times)):
        _send(_key(vk), _key(vk, flags=KEYEVENTF_KEYUP))


def type_text(text: str, delay: float = 0.01) -> None:
    for ch in text:
        code = ord(ch)
        _send(_key(scan=code, flags=KEYEVENTF_UNICODE),
              _key(scan=code, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
        time.sleep(delay)


def hotkey(*keys: str | int) -> None:
    """Press keys together, e.g. hotkey('ctrl', 'f')."""
    vks = [_vk(k) for k in keys]
    _send(*[_key(v) for v in vks], *[_key(v, flags=KEYEVENTF_KEYUP) for v in reversed(vks)])


def wheel(clicks: int) -> None:
    """Scroll the window under the mouse. Positive = up, negative = down."""
    _send(_mouse(MOUSEEVENTF_WHEEL, int(clicks) * WHEEL_DELTA))


def click_at(x: int, y: int) -> None:
    """Move the mouse to screen pixel (x, y) and left-click."""
    ctypes.windll.user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    _send(_mouse(MOUSEEVENTF_LEFTDOWN), _mouse(MOUSEEVENTF_LEFTUP))


def move_to(x: int, y: int) -> None:
    ctypes.windll.user32.SetCursorPos(int(x), int(y))
