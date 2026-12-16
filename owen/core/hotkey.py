"""Global hotkey (push-to-talk) via Win32 RegisterHotKey. No extra dependencies."""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes
from typing import Callable

log = logging.getLogger(__name__)

MODS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
NAMED_KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "pause": 0x13,
              **{f"f{i}": 0x6F + i for i in range(1, 25)}}


def parse_hotkey(text: str) -> tuple[int, int]:
    """'ctrl+alt+o' -> (modifiers, virtual-key code). Raises ValueError if it can't be parsed."""
    parts = [p.strip().lower() for p in text.split("+") if p.strip()]
    if not parts:
        raise ValueError("empty hotkey")
    mods, key = 0, parts[-1]
    for p in parts[:-1]:
        if p not in MODS:
            raise ValueError(f"unknown modifier: {p}")
        mods |= MODS[p]
    if key in NAMED_KEYS:
        vk = NAMED_KEYS[key]
    elif len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    else:
        raise ValueError(f"unknown key: {key}")
    return mods, vk


class GlobalHotkey:
    """Calls `callback` (on the hotkey thread) each time the key combo is pressed."""

    def __init__(self, combo: str, callback: Callable[[], None]) -> None:
        self.combo = combo
        self.mods, self.vk = parse_hotkey(combo)
        self.callback = callback
        self._tid: int | None = None
        self._thread: threading.Thread | None = None
        self.ok = threading.Event()

    def start(self) -> bool:
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(ready,), name="owen-hotkey", daemon=True)
        self._thread.start()
        ready.wait(2)
        return self.ok.is_set()

    def _run(self, ready: threading.Event) -> None:
        user32 = ctypes.windll.user32
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, 1, self.mods | MOD_NOREPEAT, self.vk):
            log.warning("hotkey %s is taken by another app", self.combo)
            ready.set()
            return
        self.ok.set()
        ready.set()
        log.info("push-to-talk hotkey: %s", self.combo)
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    try:
                        self.callback()
                    except Exception:  # noqa: BLE001
                        log.exception("hotkey callback failed")
        finally:
            user32.UnregisterHotKey(None, 1)

    def stop(self) -> None:
        if self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        if self._thread:
            self._thread.join(1)
