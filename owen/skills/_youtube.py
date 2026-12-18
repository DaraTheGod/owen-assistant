"""YouTube by its own parts: fill the search box, press the search button, start a result.

No keyboard and no mouse, so nothing can be typed into the wrong place (2026-12-18: the search box didn't have the cursor,
Ctrl+A selected the whole page and the letters of the song acted as shortcuts). The names of the parts are the page's own
and the same in every language. Works in the YouTube app and in a browser tab that shows YouTube."""
from __future__ import annotations

import logging
import re
import time
from typing import Any

from owen.skills import _ads, _input, _win
from owen.skills._one_reader import one_reader

log = logging.getLogger(__name__)
CLASS_NAME, AUTOMATION_ID, SUBSTRING = 30012, 30011, 2
VALUE, INVOKE = 10002, 10000
EDIT_KINDS = {50003, 50004}                       # YouTube's search box is a combo box


def video_id(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|/shorts/)([\w-]{11})", url or "")
    return m[1] if m else ""


@one_reader
def _all(hwnd: int, prop: int, value: str) -> list[Any]:
    from owen.skills import screen
    auto, _ = screen._uia()
    cond = auto.CreatePropertyConditionEx(prop, value, SUBSTRING) if prop == CLASS_NAME else auto.CreatePropertyCondition(prop, value)
    found = auto.ElementFromHandle(hwnd).FindAll(4, cond)
    return [found.GetElement(i) for i in range(found.Length)]


def _value(el: Any) -> Any:
    from owen.skills import screen
    return screen._pattern(el, VALUE, "IUIAutomationValuePattern")


def _press(el: Any) -> bool:
    from owen.skills import screen
    p = screen._pattern(el, INVOKE, "IUIAutomationInvokePattern")
    if p is None:
        return False
    p.Invoke()
    return True


def _wait(look: Any, seconds: float) -> Any:
    end = time.monotonic() + seconds
    while True:
        try:
            if got := look():
                return got
        except Exception as e:  # noqa: BLE001 - the page is being rebuilt
            log.debug("youtube: %s", type(e).__name__)
        if time.monotonic() > end:
            return None
        time.sleep(0.25)


def results(hwnd: int) -> list[tuple[str, Any]]:
    """(video id, link) of the results on the page, in order. Ads in the list lead elsewhere and are not in it."""
    out = []
    for el in _all(hwnd, AUTOMATION_ID, "video-title"):
        v = _value(el)
        if v is not None and (vid := video_id(v.CurrentValue or "")):
            out.append((vid, el))
    return out


def search(hwnd: int, query: str, seconds: float = 8) -> bool:
    """Show the results for `query`. False when this page has no search box to fill."""
    box = _wait(lambda: next((e for e in _all(hwnd, CLASS_NAME, "ytSearchboxComponentInput") if e.CurrentControlType in EDIT_KINDS), None),
                seconds)
    if box is None:
        return False
    try:
        _value(box).SetValue(query)
        time.sleep(0.15)
        button = next(iter(_all(hwnd, CLASS_NAME, "ytSearchboxComponentSearchButton")), None)
        if button is None or not _press(button):
            return False
    except Exception as e:  # noqa: BLE001
        log.info("youtube search box: %s", type(e).__name__)
        return False
    want = " ".join(query.split()).lower()        # the window is named after the search once the results are there
    return bool(_wait(lambda: want in " ".join(_input.window_title(hwnd).split()).lower() and results(hwnd), seconds))


def start(hwnd: int, vid: str = "") -> str:
    """Start the result with this id, else the first one. Returns its title, "" when nothing could be started."""
    found = results(hwnd)
    link = next((el for v, el in found if v == vid), found[0][1] if found else None)
    if link is None:
        return ""
    got = next(v for v, el in found if el is link)
    name = link.CurrentName or ""
    if not _press(link):
        return ""
    title = _wait(lambda: _ads.player(hwnd) and _playing_title(hwnd, name), 8)
    log.info("youtube: started %s (%s)", got, "the one chosen" if got == vid or not vid else "the first result")
    return title or ""


def _playing_title(hwnd: int, link_name: str) -> str:
    """The name of the window, once it is the name of the video that was chosen (the link says the same, and how long it is)."""
    title = re.sub(r"^\(\d+\)\s*", "", _input.window_title(hwnd))
    title = re.sub(r"\s+- YouTube\b.*$", "", title).strip()
    return title if len(title) > 1 and link_name.startswith(title[:40]) else ""


def window() -> int:
    """The YouTube app if it is open (the user prefers it), else a browser window showing YouTube."""
    from owen.skills import _apps
    if app := _apps.find("youtube"):
        return app[0].hwnd
    found = _win.find_window("YouTube")
    return found[0] if found else 0