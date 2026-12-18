"""Screen control like a human: scroll, press keys, click things by their visible name.

Clicking uses Windows UI Automation (via comtypes, already installed) on the window in front.
Order of preference: an element's Invoke action, else a real mouse click on its centre.
"""
from __future__ import annotations

import asyncio
import logging
import re

from owen.core.safety import Safety
from owen.skills import _input
from owen.skills._one_reader import ANSWER_MS, one_reader
from owen.skills.base import Tool, tool
from owen.skills.system import best_match, norm

log = logging.getLogger(__name__)

MAX_ELEMENTS = 4000          # big windows can have thousands of elements; stop there
INVOKE_PATTERN_ID = 10000    # UIA_InvokePatternId
SELECTION_ITEM_PATTERN_ID = 10010
TREE_SCOPE_DESCENDANTS = 4

AMOUNTS = {"a bit": 2, "a little": 2, "little": 2, "bit": 2, "": 5, "more": 5, "a lot": 15, "lot": 15}


# ---------------------------------------------------------------- scroll / keys
def scroll(direction: str = "down", amount: str | int = "") -> str:
    d = (direction or "down").lower().strip()
    if d not in ("up", "down"):
        return "I can scroll up or down."
    if isinstance(amount, (int, float)) or str(amount).isdigit():
        clicks = max(1, min(50, int(amount)))
    else:
        clicks = AMOUNTS.get(str(amount).lower().strip(), 5)
    _input.smooth_wheel(clicks if d == "up" else -clicks)
    return f"Scrolled {d}."


def parse_keys(spec: str) -> list[str]:
    """'ctrl + f' / 'control f' / 'alt tab' -> ['ctrl','f']; unknown names raise KeyError."""
    s = spec.lower().strip()
    s = re.sub(r"\b(the|key|button|keys)\b", " ", s)
    parts = [p for p in re.split(r"\s*\+\s*|\s+plus\s+|\s+", s) if p]
    # re-join two-word names ("page down", "arrow left")
    out: list[str] = []
    i = 0
    while i < len(parts):
        two = " ".join(parts[i:i + 2])
        if i + 1 < len(parts) and _input.vk_for(two) is not None:
            out.append(two)
            i += 2
            continue
        if _input.vk_for(parts[i]) is None:
            raise KeyError(parts[i])
        out.append(parts[i])
        i += 1
    if not out:
        raise KeyError(spec)
    return out


def press_key(key: str) -> str:
    try:
        keys = parse_keys(key)
    except KeyError as e:
        return f"I don't know the key {e.args[0]}."
    if keys not in (["win"], ["esc"]) and _input.close_shell_search():
        return ("The Windows Start/search panel was in front, so I closed it instead of pressing keys there. "
                "Focus the app first.")
    if len(keys) == 1:
        _input.tap(keys[0])
    else:
        _input.hotkey(*keys)
    return f"Pressed {' + '.join(keys)}."


# ---------------------------------------------------------------- UI Automation
TOGGLE_PATTERN_ID = 10015
EXPAND_COLLAPSE_PATTERN_ID = 10005
# Rows, tabs, links and plain text: Invoke/Select on these often "succeeds" without doing what a
# real click does (open the chat, play the song), so they get a real mouse click.
CLICK_TYPES = {50005, 50007, 50011, 50019, 50020, 50024, 50029}  # link, listitem, menuitem, tab, text, treeitem, dataitem
BLOCKED = "Windows blocked the click - the app may be running as administrator."

_last_hwnd: int = 0   # window the last element list came from


def _uia():
    import comtypes
    import comtypes.client
    try:   # tools run on worker threads; COM must be set up per thread
        comtypes.CoInitialize()
    except OSError:
        pass
    comtypes.client.GetModule("UIAutomationCore.dll")
    from comtypes.gen import UIAutomationClient as UIA
    try:                                          # the newer one can give up on a window that doesn't answer
        auto = comtypes.client.CreateObject(UIA.CUIAutomation8, interface=UIA.IUIAutomation2)
        auto.TransactionTimeout = ANSWER_MS
    except Exception:  # noqa: BLE001 - before Windows 8
        auto = comtypes.client.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)
    return auto, UIA


def visible_elements() -> list[tuple[str, object]]:
    """(name, element) for named, on-screen elements of the window the user means
    (the front window, skipping Owen's own windows and the terminal it runs in). Keys and tokens in names are hidden."""
    from owen.core.safety import hide_keys
    return [(hide_keys(n), el) for n, el in _visible_elements()]


@one_reader
def _visible_elements() -> list[tuple[str, object]]:
    global _last_hwnd
    auto, UIA = _uia()
    hwnd = _input.target_window()
    _last_hwnd = int(hwnd or 0)
    root = auto.ElementFromHandle(hwnd)
    try:
        return _fast_elements(auto, root)
    except Exception as e:  # noqa: BLE001 - old providers may not support caching
        log.debug("cached UIA read failed, using slow path: %s", e)
    found = root.FindAll(TREE_SCOPE_DESCENDANTS, auto.CreateTrueCondition())
    out: list[tuple[str, object]] = []
    for i in range(min(found.Length, MAX_ELEMENTS)):
        el = found.GetElement(i)
        try:
            name = (el.CurrentName or "").strip()
            if not name or el.CurrentIsOffscreen:
                continue
        except Exception:  # elements can vanish while we read them
            continue
        out.append((name, el))
    return out


CACHED_PROPS = (30005, 30022, 30001, 30003, 30004)  # Name, IsOffscreen, BoundingRect, ControlType, LocalizedControlType


def _fast_elements(auto, root) -> list[tuple[str, object]]:
    """One cross-process call: the app filters (named + on screen) and sends the properties
    we need in bulk, instead of us asking each element one by one. ~10x faster on big windows."""
    req = auto.CreateCacheRequest()
    for pid in CACHED_PROPS:
        req.AddProperty(pid)
    cond = auto.CreateAndCondition(
        auto.CreatePropertyCondition(30022, False),                         # not offscreen
        auto.CreateNotCondition(auto.CreatePropertyCondition(30005, "")))  # has a name
    found = root.FindAllBuildCache(TREE_SCOPE_DESCENDANTS, cond, req)
    out: list[tuple[str, object]] = []
    for i in range(min(found.Length, MAX_ELEMENTS)):
        el = found.GetElement(i)
        try:
            name = (el.CachedName or "").strip()
        except Exception:  # noqa: BLE001
            continue
        if name:
            out.append((name, el))
    return out


def prop(el, name: str):
    """A property from the bulk cache if we have it, else asked live."""
    try:
        return getattr(el, "Cached" + name)
    except Exception:  # noqa: BLE001 - not cached (slow path / fakes)
        return getattr(el, "Current" + name)


def pick_element(target: str, names: list[str]) -> int | None:
    """Index of the best name for target: exact/prefix/word/fuzzy, else 'contains'."""
    hit = best_match(target, names)
    if hit is not None:
        return names.index(hit)
    t = norm(target)
    for i, n in enumerate(names):  # long rows like "Song title • Artist • 3:21"
        if t and t in norm(n):
            return i
    return None


def centre(el) -> tuple[int, int] | None:
    """Centre of an element on screen, or None if it has no real size."""
    try:
        r = el.CurrentBoundingRectangle   # live: the page may have scrolled since
    except Exception:  # noqa: BLE001
        return None
    if r.right - r.left < 2 or r.bottom - r.top < 2:
        return None
    return (r.left + r.right) // 2, (r.top + r.bottom) // 2


def _rect(el) -> tuple[int, int, int, int] | None:
    try:
        r = el.CurrentBoundingRectangle
        return r.left, r.top, r.right, r.bottom
    except Exception:  # noqa: BLE001
        return None


def _pattern(el, pid: int, iface_name: str):
    try:
        from comtypes.gen import UIAutomationClient as UIA
        pat = el.GetCurrentPattern(pid)
        return pat.QueryInterface(getattr(UIA, iface_name)) if pat else None
    except Exception:  # noqa: BLE001
        return None


def _control_type(el) -> int:
    try:
        return int(prop(el, "ControlType"))
    except Exception:  # noqa: BLE001
        return 0


def _activate(el) -> tuple[bool, str]:
    """Click an element. Returns (worked, how-or-why-not)."""
    _input.focus_window(_last_hwnd)
    pos = centre(el)
    if pos and _last_hwnd:                         # a floating widget may sit on top of it
        pos = _input.clear_point(_last_hwnd, pos, _rect(el))[0]
    if _control_type(el) in CLICK_TYPES and pos:
        return (True, "clicked") if _input.click_at(*pos) else (False, BLOCKED)
    for pid, iface, method in ((INVOKE_PATTERN_ID, "IUIAutomationInvokePattern", "Invoke"),
                               (TOGGLE_PATTERN_ID, "IUIAutomationTogglePattern", "Toggle"),
                               (EXPAND_COLLAPSE_PATTERN_ID, "IUIAutomationExpandCollapsePattern", "Expand")):
        pat = _pattern(el, pid, iface)
        if pat is None:
            continue
        try:
            getattr(pat, method)()
            return True, "invoked"
        except Exception:  # noqa: BLE001
            continue
    sel = _pattern(el, SELECTION_ITEM_PATTERN_ID, "IUIAutomationSelectionItemPattern")
    if sel is not None:
        try:
            sel.Select()
        except Exception:  # noqa: BLE001
            pass
    if pos:
        return (True, "clicked") if _input.click_at(*pos) else (False, BLOCKED)
    if sel is not None:
        return True, "selected"
    return False, "it has no place on the screen I can click"


def click_on_screen(name: str) -> str:
    target = re.sub(r"^(on |the |button |link )+", "", (name or "").lower()).strip()
    if not target:
        return "What should I click?"
    try:
        elems = visible_elements()
    except Exception as e:  # noqa: BLE001
        log.warning("UI Automation failed: %s", e)
        return "I can't read this window."
    idx = pick_element(target, [n for n, _ in elems])
    if idx is None:
        return f"I don't see {name} on the screen."
    label, el = elems[idx]
    ok, how = _activate(el)
    log.info("click_on_screen %r -> %r (%s)", name, label[:60], how)
    return f"Clicked {label[:60]}." if ok else f"I found {label[:60]} but couldn't click it: {how}"


def read_screen(limit: int = 40) -> str:
    """Names of visible things in the window in front (for the agent to look before acting)."""
    try:
        elems = visible_elements()
    except Exception:  # noqa: BLE001
        return "I can't read this window."
    seen: list[str] = []
    for n, _ in elems:
        if n not in seen:
            seen.append(n)
        if len(seen) >= limit:
            break
    return "Visible: " + "; ".join(s[:80] for s in seen) if seen else "Nothing readable in this window."


async def _bg(fn, *a):
    return await asyncio.to_thread(fn, *a)


# ---------------------------------------------------------------- registration
def setup(context: dict) -> list[Tool]:
    async def scroll_t(direction: str = "down", amount: str = "") -> str:
        return await _bg(scroll, direction, amount)

    async def press_t(key: str) -> str:
        return await _bg(press_key, key)

    async def click_t(name: str) -> str:
        """Instant when the name is on the screen; otherwise look at the picture ("the second video")."""
        from owen.skills._operator import _COMMIT, operate
        if not _COMMIT.search(name or ""):       # send/delete/buy buttons go through the confirming loop
            out = await _bg(click_on_screen, name)
            if not out.startswith(("I don't see", "I found", "I can't read")):
                return out
        if not context.get("llm"):
            return f"I don't see {name} on the screen."
        return await operate(context, f"In the window in front, click this: {name}")

    async def read_t(limit: int = 40) -> str:
        return await _bg(read_screen, limit)

    return [
        tool("scroll", "Scroll the window in front up or down. amount: 'a bit', 'a lot' or a number of wheel clicks.",
             {"direction": {"type": "string", "enum": ["up", "down"]}, "amount": {"type": "string"}})(scroll_t),
        tool("press_key", "Press a key or shortcut in the window in front, e.g. 'enter', 'esc', 'ctrl+f', 'space'.",
             {"key": {"type": "string"}}, safety=Safety.NOTIFY, describe=lambda a: f"Pressing {a.get('key')}")(press_t),
        tool("click_on_screen", "Click a button, link, song, chat or other item by its visible name in the window in front.",
             {"name": {"type": "string"}}, safety=Safety.NOTIFY, describe=lambda a: f"Clicking {a.get('name')}")(click_t),
        tool("read_screen", "List the names of visible buttons/items in the window in front (look before you click).",
             {"limit": {"type": "integer"}})(read_t),
    ]
