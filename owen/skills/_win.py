"""Small Win32 helpers: find a window by title, bring it to the front, find Chrome."""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from pathlib import Path

BROWSER_MARKS = (" - google chrome", " - microsoft edge", " - brave", " - opera", " - mozilla firefox")


def chrome_path() -> str | None:
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"):
        base = os.environ.get(env)
        if base:
            p = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if p.exists():
                return str(p)
    return None


def windows() -> list[tuple[int, str]]:
    """Visible top-level windows as (hwnd, title)."""
    if os.name != "nt":
        return []
    user32 = ctypes.windll.user32
    out: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                out.append((int(hwnd), buf.value))
        return True

    user32.EnumWindows(cb, 0)
    return out


def is_browser_tab(title: str) -> bool:
    t = title.lower()
    return any(t.endswith(m) for m in BROWSER_MARKS)


SKIP_MARKS = (" - visual studio code", " - cursor", "owen")


def page_title(title: str) -> str:
    """Window title without the ' - Google Chrome' style suffix, lowercased."""
    t = title.lower()
    for m in BROWSER_MARKS:
        if t.endswith(m):
            return t[: -len(m)]
    return t


def find_window(part: str, wins: list[tuple[int, str]] | None = None) -> tuple[int, str] | None:
    """First window whose title contains `part`; browser tabs win over app windows."""
    p = part.lower()
    hits = [(h, t) for h, t in (windows() if wins is None else wins)
            if p in page_title(t) and not t.lower().endswith(SKIP_MARKS)]
    hits.sort(key=lambda w: not is_browser_tab(w[1]))
    return hits[0] if hits else None


def focus(hwnd: int) -> bool:
    if os.name != "nt":
        return False
    user32 = ctypes.windll.user32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.keybd_event(0x12, 0, 0, 0)  # tap Alt so Windows lets us take the foreground
    user32.keybd_event(0x12, 0, 2, 0)
    return bool(user32.SetForegroundWindow(hwnd))
