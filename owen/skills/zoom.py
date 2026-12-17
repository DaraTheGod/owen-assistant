"""Zoom: the page or document in front (like Ctrl + mouse wheel), or the whole screen (Windows Magnifier)."""
from __future__ import annotations

import asyncio
import time

from owen.skills import _input
from owen.skills.base import Tool, tool

STEPS = {"a bit": 1, "a little": 1, "": 2, "more": 2, "a lot": 5}


def zoom(direction: str = "in", amount: str = "", target: str = "page") -> str:
    way, n = direction.strip().lower(), STEPS.get(str(amount or "").strip().lower(), 2)
    if target == "screen":
        if way == "reset":
            return "Back to normal size." if _input.hotkey("win", "esc") else "I couldn't reach the magnifier."
        ok = all([_input.hotkey("win", "=" if way == "in" else "-") for _ in range(n)])
        return f"Zoomed the screen {way}." if ok else "I couldn't reach the magnifier."
    hwnd = int(_input.target_window() or 0)
    if not hwnd:
        return "I don't see a window to zoom."
    _input.focus_window(hwnd)
    if way == "reset":
        return "Back to normal size." if _input.hotkey("ctrl", "0") else "I couldn't zoom there."
    x, y = _input.centre_of(hwnd)
    spot, _ = _input.clear_point(hwnd, (x, y))
    _input.move_to(*(spot or (x, y)))
    for _ in range(n):
        if not _input.ctrl_wheel(1 if way == "in" else -1):
            return "I couldn't zoom there."
        time.sleep(0.12)
    return f"Zoomed {way}."


def setup(context: dict) -> list[Tool]:
    async def zoom_t(direction: str = "in", amount: str = "", target: str = "page") -> str:
        return await asyncio.to_thread(zoom, direction, amount, target)

    return [tool("zoom", "Make what is on the screen bigger or smaller, so it is easier to read. target 'page' = the page, document "
                 "or picture in front; 'screen' = the whole screen with the magnifier. reset = normal size.",
                 {"direction": {"type": "string", "enum": ["in", "out", "reset"]},
                  "amount": {"type": "string", "enum": ["a bit", "more", "a lot"]},
                  "target": {"type": "string", "enum": ["page", "screen"]}})(zoom_t)]
