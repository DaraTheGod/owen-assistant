"""Read ALL the text of the page or document in a window, also the part that is scrolled out of sight.

Not a screenshot: Windows UI Automation hands over the real text (browsers, Word, PDF viewers, editors, mail)."""
from __future__ import annotations

import logging
import re
import time
from owen.skills._one_reader import one_reader

log = logging.getLogger(__name__)
MAX_TEXT = 200_000
TEXT_PATTERN, HAS_TEXT_PATTERN = 10014, 30040
DOCUMENT, EDIT, TEXT = 50030, 50004, 50020

_SECRET_LINE = re.compile(r"(?i)\b([\w-]*(?:password|passwd|secret|token|api[_-]?key)[\w-]*\s*[=:]\s*)\S+")


def tidy(text: str) -> str:
    """Plain lines without gaps; anything that looks like a stored password or key is hidden."""
    from owen.core.safety import hide_keys
    text = re.sub(r"[ \t\u00a0\ufffc\u200b]+", " ", text.replace("\r\n", "\n").replace("\r", "\n"))
    return hide_keys(_SECRET_LINE.sub(r"\1[hidden]", re.sub(r"\s*\n\s*", "\n", text))).strip()


def read_window(hwnd: int, wait: float = 3.0) -> str:
    """The whole text of the window. Browsers only prepare their text when first asked, so try again for a moment."""
    until = time.monotonic() + wait
    text = _read(hwnd)
    while len(text) < 200 and time.monotonic() < until:
        time.sleep(0.5)
        text = max(text, _read(hwnd), key=len)
    return text


@one_reader
def _read(hwnd: int) -> str:
    """The whole text of the biggest document in the window; without one, the names of everything in it."""
    from owen.skills import screen
    auto, _ = screen._uia()
    root = auto.ElementFromHandle(hwnd)
    has_text = auto.CreatePropertyCondition(HAS_TEXT_PATTERN, True)
    for kind in (DOCUMENT, EDIT):
        found = root.FindAll(4, auto.CreateAndCondition(has_text, auto.CreatePropertyCondition(30003, kind)))
        best = ""
        for i in range(min(found.Length, 40)):
            el = found.GetElement(i)
            try:
                if el.CurrentIsPassword:
                    continue
                pattern = screen._pattern(el, TEXT_PATTERN, "IUIAutomationTextPattern")
                text = tidy(pattern.DocumentRange.GetText(MAX_TEXT) or "") if pattern else ""
            except Exception as e:  # noqa: BLE001 - parts can vanish while we read
                log.debug("unreadable part: %s", type(e).__name__)
                continue
            best = max(best, text, key=len)
        if len(best) > 200:
            return best
    req = auto.CreateCacheRequest()
    req.AddProperty(30005)
    found = root.FindAllBuildCache(4, auto.CreatePropertyCondition(30003, TEXT), req)
    names = [found.GetElement(i).CachedName or "" for i in range(min(found.Length, 4000))]
    return max(best, tidy("\n".join(dict.fromkeys(n for n in names if n.strip()))), key=len)


def read_front() -> tuple[str, str]:
    """(window title, whole text) of the window the user means."""
    from owen.skills import _input
    hwnd = _input.target_window()
    return _input.window_title(hwnd), read_window(hwnd)
