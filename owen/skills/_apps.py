"""Which open windows belong to the app the user names: "Telegram", "VS Code", "the YouTube app", "the browser".

Installed web apps (the YouTube app) run inside chrome.exe, so a process name alone can't tell them from the browser: an
app window is a browser window whose title has no " - Google Chrome" at the end. "The browser" means only real browser
windows, so closing it leaves the YouTube app open (2026-12-18 it closed both, then opened YouTube again)."""
from __future__ import annotations

import ctypes
import logging
import re
import time
from dataclasses import dataclass
from ctypes import wintypes
from pathlib import Path

from owen.skills import _input, _win

log = logging.getLogger(__name__)
BROWSERS = {"chrome.exe", "msedge.exe", "brave.exe", "opera.exe", "firefox.exe", "vivaldi.exe"}
BROWSER_NAMES = {"browser", "web browser", "internet", "chrome", "google chrome", "edge", "microsoft edge", "brave",
                 "firefox", "opera", "vivaldi"}
STORE_HOST = "applicationframehost.exe"           # Store apps (Calculator, Settings, Photos) live in this one
NOT_APPS = {"program manager", "windows input experience", "microsoft text input application"}
SHELL = {"searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe", "textinputhost.exe",
         "lockapp.exe", "searchapp.exe"}


@dataclass
class Win:
    hwnd: int
    title: str
    process: str

    @property
    def tab(self) -> bool:
        """A browser window (its title is the page in front, then the browser's name)."""
        return self.process in BROWSERS and _win.is_browser_tab(self.title)

    @property
    def web_app(self) -> bool:
        return self.process in BROWSERS and not self.tab


def _cloaked(hwnd: int) -> bool:
    """Store apps that are closed or suspended keep an invisible window."""
    v = wintypes.DWORD()
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(v), ctypes.sizeof(v))
    except OSError:
        return False
    return bool(v.value)


def _tool_window(hwnd: int) -> bool:
    """Not in the taskbar: floating widgets and Owen's glow (WS_EX_TOOLWINDOW), and popups that belong to another
    window (menus, flyouts, "PopupHost"), unless they ask for a taskbar button (WS_EX_APPWINDOW)."""
    u = ctypes.windll.user32
    u.GetWindowLongW.restype = ctypes.c_long
    u.GetWindow.restype = ctypes.c_void_p
    ex = u.GetWindowLongW(wintypes.HWND(hwnd), -20)
    return bool(ex & 0x80) or (bool(u.GetWindow(wintypes.HWND(hwnd), 4)) and not ex & 0x40000)


def open_windows() -> list[Win]:
    """The app windows a person sees in the taskbar, front to back."""
    out = []
    for h, title in _win.windows():
        if title.strip().lower() in NOT_APPS or _input.is_own_window(h) or _tool_window(h) or _cloaked(h):
            continue
        p = _input.process_name(h)
        if p and p not in SHELL:
            out.append(Win(h, title, p))
    return out


NICE = {"code": "VS Code", "chrome": "Chrome", "msedge": "Edge", "spotify": "Spotify", "telegram": "Telegram",
        "explorer": "File Explorer", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "mspaint": "Paint",
        "notepad": "Notepad", "discord": "Discord", "windowsterminal": "Terminal", "olk": "Outlook", "firefox": "Firefox"}


def label(w: Win) -> str:
    """What a person calls this window: "VS Code", "YouTube", "Chrome"."""
    stem = Path(w.process).stem.lower()
    if w.web_app or w.process == STORE_HOST:
        return w.title.split(" - ")[-1].strip() or w.title
    return NICE.get(stem, stem.capitalize())


def clean_name(name: str) -> str:
    n = re.sub(r"^(the|my)\s+", "", name.strip().lower())
    return re.sub(r"\s+(app|application|window|program|desktop app)$", "", n).strip()


def wants_app(name: str) -> bool:
    """"the YouTube app": the user said app, so not the site in the browser."""
    return bool(re.search(r"\b(app|application)$", name.strip().lower()))


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def find(name: str, wins: list[Win] | None = None) -> list[Win]:
    """Open windows of the named app, front to back. App windows only: a site in a browser tab is not "the app"."""
    from owen.skills.system import PROCESS_NAMES, SPOKEN_NAMES
    wins = open_windows() if wins is None else wins
    key = clean_name(name)
    key = SPOKEN_NAMES.get(key, key).lower()
    if key in ("file explorer", "explorer", "files", "folder", "folders"):     # explorer.exe is also the taskbar
        return [w for w in wins if w.process == "explorer.exe" and _input.window_class(w.hwnd) == "CabinetWClass"]
    if key in BROWSER_NAMES:
        want = {"chrome": "chrome.exe", "google chrome": "chrome.exe", "edge": "msedge.exe", "microsoft edge": "msedge.exe",
                "brave": "brave.exe", "firefox": "firefox.exe", "opera": "opera.exe", "vivaldi": "vivaldi.exe"}.get(key)
        return [w for w in wins if w.tab and (want is None or w.process == want)]
    stems = [_norm(s) for s in PROCESS_NAMES.get(key) or [key]]
    stems = [s for s in stems if s]
    by_process = [w for w in wins if w.process not in BROWSERS | {STORE_HOST}
                  and any((st := _norm(Path(w.process).stem)) == s or (len(s) >= 4 and st.startswith(s)) for s in stems)]
    if by_process:
        return by_process
    word = re.compile(r"(^|\W)" + re.escape(key) + r"($|\W)", re.I)   # web apps and Store apps: known by their title
    return [w for w in wins if (w.web_app or w.process == STORE_HOST) and word.search(w.title)]


def _tab_items(hwnd: int) -> list:  # noqa: ANN401 - UIA elements
    from owen.skills import screen
    from owen.skills._one_reader import one_reader

    @one_reader
    def read() -> list:
        auto, _ = screen._uia()
        found = auto.ElementFromHandle(hwnd).FindAll(4, auto.CreatePropertyCondition(30003, 50019))      # TabItem
        return [found.GetElement(i) for i in range(found.Length)]
    return read()


def browser_tabs() -> dict[tuple, str]:
    """Every tab of every browser window: (window, the tab's own id) -> its name. The id stays while the tab lives,
    whatever page it shows, so a tab opened by Owen is known again later."""
    out: dict[tuple, str] = {}
    for w in open_windows():
        if not w.tab:
            continue
        try:
            for t in _tab_items(w.hwnd):
                out[(w.hwnd, tuple(t.GetRuntimeId()))] = t.CurrentName or ""
        except Exception as e:  # noqa: BLE001 - the window went away
            log.debug("tabs: %s", type(e).__name__)
    return out


def close_tab(key: tuple) -> bool:
    """Close this one tab with its own X (only that tab, never the window's other tabs)."""
    from owen.skills import screen
    hwnd, rid = key
    try:
        tab = next((t for t in _tab_items(hwnd) if tuple(t.GetRuntimeId()) == rid), None)
        if tab is None:
            return False
        auto, _ = screen._uia()
        buttons = tab.FindAll(4, auto.CreatePropertyCondition(30003, 50000))
        if not buttons.Length:
            return False
        close = screen._pattern(buttons.GetElement(buttons.Length - 1), 10000, "IUIAutomationInvokePattern")
        if close is None:
            return False
        close.Invoke()
        return True
    except Exception as e:  # noqa: BLE001
        log.info("closing a tab: %s", type(e).__name__)
        return False


def close_site_tabs(site: str, most: int = 6) -> int:
    """Close every browser tab that shows this site, also when another tab is in front; nothing else. Returns how many."""
    key, closed = clean_name(site), 0
    for win in [w for w in open_windows() if w.tab]:
        while closed < most and _close_one(win, key):
            closed += 1
            time.sleep(0.3)
    if closed:
        log.info("closed %d %s tab(s) in the browser", closed, site)
    return closed


def _close_one(win: Win, key: str) -> bool:
    from owen.skills import screen
    from owen.skills._one_reader import one_reader

    @one_reader
    def close_button():  # noqa: ANN202
        auto, _ = screen._uia()
        tabs = auto.ElementFromHandle(win.hwnd).FindAll(4, auto.CreatePropertyCondition(30003, 50019))   # TabItem
        for i in range(tabs.Length):
            tab = tabs.GetElement(i)
            if key in (tab.CurrentName or "").lower():
                buttons = tab.FindAll(4, auto.CreatePropertyCondition(30003, 50000))                      # its X
                if buttons.Length:
                    return screen._pattern(buttons.GetElement(buttons.Length - 1), 10000, "IUIAutomationInvokePattern")
        return None
    try:
        if (button := close_button()) is not None:
            button.Invoke()
            return True
    except Exception as e:  # noqa: BLE001 - the window went away
        log.info("closing a tab: %s", type(e).__name__)
        return False
    title = _input.window_title(win.hwnd)          # no tab strip to read: only the page in front can go, with Ctrl+W
    if _win.is_browser_tab(title) and key in _win.page_title(title) and _input.focus_window(win.hwnd):
        time.sleep(0.15)
        if key in _win.page_title(_input.window_title(win.hwnd)):
            _input.hotkey("ctrl", "w")
            return True
    return False