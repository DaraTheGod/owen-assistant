"""Computer control: apps, volume, media, battery, files, timers, power, settings."""
from __future__ import annotations

import difflib
import json
import logging
import os
import re
import subprocess
import time
from pathlib import Path

import psutil

from owen.core.safety import Safety
from owen.core.tasks import human_duration
from owen.skills import _ads, _input, _player
from owen.skills.base import Tool, tool

log = logging.getLogger(__name__)
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW

# ---------------------------------------------------------------- apps
ALIASES: dict[str, str] = {
    "notepad": "notepad.exe", "calculator": "calc.exe", "calc": "calc.exe",
    "settings": "ms-settings:", "windows settings": "ms-settings:",
    "file explorer": "explorer.exe", "explorer": "explorer.exe", "files": "explorer.exe",
    "task manager": "taskmgr.exe", "paint": "mspaint.exe", "command prompt": "cmd.exe",
    "cmd": "cmd.exe", "terminal": "wt.exe", "powershell": "powershell.exe",
    "control panel": "control.exe", "snipping tool": "ms-screenclip:",
    "camera": "microsoft.windows.camera:", "store": "ms-windows-store:",
    "mail": "outlookmail:", "calendar": "outlookcal:", "clock": "ms-clock:",
    "bluetooth": "ms-settings:bluetooth", "wifi": "ms-settings:network-wifi",
}
SPOKEN_NAMES = {"vs code": "Visual Studio Code", "vscode": "Visual Studio Code"}
URI_SCHEMES: dict[str, str] = {
    "telegram": "tg://", "spotify": "spotify:", "discord": "discord://",
    "steam": "steam://open/main", "zoom": "zoommtg://", "teams": "msteams:",
    "whatsapp": "whatsapp:", "messenger": "fb-messenger://",
}
# process names for closing apps whose exe name differs from the spoken name
PROCESS_NAMES: dict[str, list[str]] = {
    "vs code": ["code"], "vscode": ["code"], "visual studio code": ["code"],
    "chrome": ["chrome"], "google chrome": ["chrome"], "edge": ["msedge"],
    "word": ["winword"], "excel": ["excel"], "powerpoint": ["powerpnt"],
    "calculator": ["calculatorapp"], "file explorer": [], "explorer": [],
    "task manager": ["taskmgr"], "notepad": ["notepad"], "telegram": ["telegram"],
    "spotify": ["spotify"], "discord": ["discord"], "teams": ["ms-teams", "teams"],
    "outlook": ["olk", "outlook"], "paint": ["mspaint"],
    # 2026-12-19: "close the terminal" found no window (only "wt" was known), so the screen operator went looking and
    # opened PowerShell again and again. Every console a person calls "the terminal":
    "terminal": ["windowsterminal", "wt", "openconsole", "powershell", "pwsh", "cmd", "conhost"],
    "windows terminal": ["windowsterminal", "wt", "openconsole"], "the terminal": ["windowsterminal", "wt", "powershell", "pwsh", "cmd"],
    "powershell": ["powershell", "pwsh"], "command prompt": ["cmd"], "cmd": ["cmd"],
}
CONSOLES = {"windowsterminal", "wt", "openconsole", "powershell", "pwsh", "cmd", "conhost"}


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def best_match(query: str, names: list[str], cutoff: float = 0.75) -> str | None:
    """Exact > prefix > whole-word contains > fuzzy."""
    q = norm(query)
    if not q:
        return None
    by_norm = {norm(n): n for n in names}
    if q in by_norm:
        return by_norm[q]
    starts = sorted((n for k, n in by_norm.items() if k.startswith(q)), key=len)
    if starts:
        return starts[0]
    words = sorted((n for n in names if q in [norm(w) for w in re.split(r"\W+", n)]), key=len)
    if words:
        return words[0]
    if len(q) >= 4:                               # 'teams' in 'Microsoft Teams (work)', but never 'word' in 'Password'
        contains = sorted((n for n in names if any(norm(n[m.start():]).startswith(q) for m in re.finditer(r"\b\w", n))), key=len)
        if contains:
            return contains[0]
    said = [w for w in re.split(r"\W+", query) if w]
    if len(said) > 1 and (rest := best_match(" ".join(said[1:]), names, cutoff=1.0)):
        return rest                               # 'Microsoft Word' -> 'Word', 'Google Chrome' -> 'Chrome'
    close = difflib.get_close_matches(q, list(by_norm), n=3, cutoff=cutoff)
    for k in close:                               # every word said must be in the name: 'Microsoft Word' is not 'Microsoft To Do'
        theirs = [norm(w) for w in re.split(r"\W+", by_norm[k]) if w]
        if all(difflib.get_close_matches(norm(w), theirs, n=1, cutoff=0.75) for w in said):
            return by_norm[k]
    return None


def start_menu_shortcuts() -> dict[str, Path]:
    roots = [Path(os.environ.get("ProgramData", r"C:\ProgramData")),
             Path(os.environ.get("APPDATA", ""))]
    out: dict[str, Path] = {}
    for r in roots:
        base = r / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        if base.exists():
            for p in base.rglob("*.lnk"):
                name = p.stem
                if "uninstall" in name.lower():
                    continue
                out.setdefault(name, p)
    return out


_start_apps: tuple[float, dict[str, str]] | None = None


def start_apps() -> dict[str, str]:
    """Name -> AppID from Get-StartApps (includes Store apps). Cached for 10 minutes."""
    global _start_apps
    if _start_apps and time.time() - _start_apps[0] < 600:
        return _start_apps[1]
    try:
        raw = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW).stdout
        items = json.loads(raw or "[]")
        items = [items] if isinstance(items, dict) else items
        apps = {i["Name"]: i["AppID"] for i in items if i.get("Name") and i.get("AppID")}
    except Exception:
        log.exception("Get-StartApps failed")
        apps = {}
    _start_apps = (time.time(), apps)
    return apps


_LINK = re.compile(r"[a-z][a-z0-9+.-]+:", re.I)


def launch(target: str) -> None:
    """Open an exe, shortcut or URI the way double-clicking would."""
    if _LINK.match(target):                       # "spotify:search:x", "ms-settings:", "https://..."; not "C:\\x"
        os.startfile(target)
    elif target.endswith((".exe", ".lnk")) or Path(target).exists():
        try:
            os.startfile(target)
        except OSError:
            subprocess.Popen([target], creationflags=NO_WINDOW)
    else:  # command on PATH, e.g. "code"
        subprocess.Popen(target, shell=True, creationflags=NO_WINDOW)


def _handles(uri: str) -> bool:
    """Is there a program for this kind of link ('tg://')? Otherwise Windows pops up a question."""
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, uri.split(":")[0] or "?"))
        return True
    except OSError:
        return False


def registered_app(name: str) -> str | None:
    """Programs Windows knows by their file ('winword.exe') even without a Start menu entry, like Word."""
    import winreg
    for exe in (PROCESS_NAMES.get(name.strip().lower()) or [norm(name)]):
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                path = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}.exe").strip('"')
            except OSError:
                continue
            if path and Path(os.path.expandvars(path)).exists():
                return os.path.expandvars(path)
    return None


def find_app(name: str) -> str:
    """Is it installed? Checked before anything is opened or clicked."""
    name = SPOKEN_NAMES.get(name.strip().lower(), name)
    key = name.strip().lower()
    if key in ALIASES or _handles(URI_SCHEMES.get(key, "")):
        return f"Yes, {name} is on this laptop. open_app opens it."
    names = list(dict.fromkeys([*start_menu_shortcuts(), *start_apps()]))
    hit = best_match(name, names)
    if hit:
        return f"Yes, installed as '{hit}'. open_app opens it."
    if registered_app(name):
        return f"Yes, {name} is installed. open_app opens it."
    near = difflib.get_close_matches(name, names, n=3, cutoff=0.6)
    return f"No, there is no app called {name} on this laptop." + (f" Similar names: {', '.join(near)}." if near else "")


def apps_named_in(text: str) -> list[str]:
    """Installed apps whose whole name is in the text ('open Telegram and ...' -> ['Telegram Desktop'])."""
    words = f" {' '.join(re.findall(r'[a-z0-9+#]+', text.lower()))} "
    found = []
    for n in dict.fromkeys([*start_menu_shortcuts(), *start_apps()]):
        parts = re.findall(r"[a-z0-9+#]+", n.lower())
        short = " ".join(p for p in parts if p not in ("desktop", "app", "microsoft", "google"))
        if len(short) > 2 and (f" {' '.join(parts)} " in words or f" {short} " in words):
            found.append(n)
    return found[:8]


def open_installed_app(name: str) -> str | None:
    """Launch an installed app whose Start-menu name is exactly `name` (e.g. a YouTube app or PWA).
    Returns the app's name, or None if there isn't one. Exact match only, so 'google' never opens Chrome."""
    want = norm(name)
    if not want:
        return None
    for label, path in start_menu_shortcuts().items():
        if norm(label) == want:
            os.startfile(str(path))
            return label
    for label, app_id in start_apps().items():
        if norm(label) == want:
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])
            return label
    return None


def open_app(name: str) -> str:
    """Open an app; when it is open already, put it in front. Asking for the app of a site (the YouTube app) closes that
    site's tabs in the browser: the user chose the app instead."""
    from owen.skills import _apps
    name = re.sub(r"^(the|my)\s+|\s+(app|application|desktop app)$", "", name.strip(), flags=re.I).strip() or name
    if found := _apps.find(name):
        w = found[0]
        _input.focus_window(w.hwnd)
        return f"{_apps.label(w)} is already open; it's in front now." + _closed_tabs(name, w)
    said = _launch_app(name)
    return said + (_closed_tabs(name) if said.startswith("Opening") else "")


def _closed_tabs(name: str, app: object | None = None) -> str:
    from owen.skills import _apps
    from owen.skills.web import SITES, site_key
    key = site_key(_apps.clean_name(name))
    if key not in SITES or (app is not None and not getattr(app, "web_app", False)):
        return ""
    n = _apps.close_site_tabs(key)
    if app is not None and n:
        _input.focus_window(app.hwnd)             # closing a tab may have brought the browser up
    return f" I closed the {name} tab{'s' if n > 1 else ''} in the browser." if n else ""


def _launch_app(name: str) -> str:
    name = SPOKEN_NAMES.get(name.strip().lower(), name)
    key = name.strip().lower()
    if key in ALIASES:
        launch(ALIASES[key])
        return f"Opening {name}."
    lnks = start_menu_shortcuts()
    hit = best_match(name, list(lnks))
    if hit:
        os.startfile(str(lnks[hit]))
        return f"Opening {hit}."
    apps = start_apps()
    hit = best_match(name, list(apps))
    if hit:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{apps[hit]}"])
        return f"Opening {hit}."
    if path := registered_app(name):
        launch(path)
        return f"Opening {name}."
    if _handles(URI_SCHEMES.get(key, "")):
        try:
            os.startfile(URI_SCHEMES[key])
            return f"Opening {name}."
        except OSError:
            pass
    near = difflib.get_close_matches(name, list(dict.fromkeys([*lnks, *apps])), n=2, cutoff=0.6)
    return (f"I can't find an app called {name} on this laptop. "
            + (f"Did you mean {' or '.join(near)}?" if near else "Shall I try its website instead?"))


def close_app(name: str) -> str:
    """Close its windows the way the X button does (it may still ask to save). Only with no window left to close is the
    program stopped. "The browser" is the browser's windows only: installed web apps like YouTube stay open."""
    from owen.skills import _apps
    if wins := _apps.find(name):
        import ctypes
        u = ctypes.windll.user32
        for w in wins:
            u.PostMessageW(w.hwnd, 0x10, 0, 0)    # WM_CLOSE
        end = time.monotonic() + 3
        while time.monotonic() < end and any(u.IsWindowVisible(w.hwnd) for w in wins):
            time.sleep(0.2)
        nice = _apps.label(wins[0])
        if any(u.IsWindowVisible(w.hwnd) for w in wins):
            return f"{nice} didn't close; it may be asking whether to save something."
        return f"Closed {nice}."
    if _apps.clean_name(name) in _apps.BROWSER_NAMES:
        return "There is no browser window open."  # its processes also run the installed web apps: never stop them
    from owen.skills.web import SITES, site_key
    if site_key(_apps.clean_name(name)) in SITES and (n := _apps.close_site_tabs(site_key(_apps.clean_name(name)))):
        return f"Closed the {name} tab{'s' if n > 1 else ''}."
    key = name.strip().lower()
    targets = PROCESS_NAMES.get(key) or [norm(name)]
    if set(targets) & CONSOLES:
        # Consoles also run unseen (VS Code's terminal, Owen's own commands, other tools): with no window there is
        # nothing the user means, and stopping those processes would break other work.
        return f"No {name} window is open, so there is nothing to close."
    killed = 0
    for p in psutil.process_iter(["name", "pid"]):
        pname = norm(Path(p.info["name"] or "").stem)
        if pname and any(pname == t or (len(t) >= 4 and pname.startswith(t)) for t in targets):
            try:
                p.terminate()
                killed += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    return f"Closed {name}." if killed else f"{name} doesn't seem to be running."


# ---------------------------------------------------------------- volume & media
def _endpoint():
    import comtypes
    from pycaw.pycaw import AudioUtilities
    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    return AudioUtilities.GetSpeakers().EndpointVolume


def get_volume() -> int:
    return round(_endpoint().GetMasterVolumeLevelScalar() * 100)


def volume(action: str, amount: int | None = None) -> str:
    """action: up | down | set | mute | unmute."""
    action = action.lower()
    try:
        ep = _endpoint()
        cur = round(ep.GetMasterVolumeLevelScalar() * 100)
        if action == "mute":
            ep.SetMute(1, None)
            return "Muted."
        if action == "unmute":
            ep.SetMute(0, None)
            return f"Unmuted, volume is {cur} percent."
        step = amount if amount is not None else 10
        new = {"up": cur + step, "down": cur - step}.get(action, amount if amount is not None else cur)
        new = max(0, min(100, int(new)))
        ep.SetMute(0, None)
        ep.SetMasterVolumeLevelScalar(new / 100, None)
        return f"Volume {new} percent."
    except Exception:
        log.exception("pycaw failed, falling back to media keys")
        keys = {"up": "volume_up", "down": "volume_down", "mute": "volume_mute", "unmute": "volume_mute"}
        _input.tap(keys.get(action, "volume_up"), times=max(1, (amount or 10) // 2) if action in ("up", "down") else 1)
        return "Done."


def media(action: str) -> str:
    """action: play | pause | play_pause | next | previous | stop."""
    a = action.lower()
    key = {"play": "play_pause", "pause": "play_pause", "resume": "play_pause",
           "play_pause": "play_pause", "next": "next", "skip": "next",
           "previous": "previous", "back": "previous", "stop": "stop"}.get(a, "play_pause")
    if key == "next":                             # "skip" during an ad means the ad, not the song after it
        hwnd = _ads.video_window()
        if hwnd and _ads.showing(hwnd):
            return _ads.skip_now()
    if not _player.control({"play_pause": "pause" if a == "pause" else "play"}.get(key, key)):
        _input.tap(key)                           # no player that Windows knows: the media key may still work
    return {"next": "Next track.", "previous": "Previous track.", "stop": "Stopped."}.get(key, "Done.")


# ---------------------------------------------------------------- battery & files
def battery() -> str:
    b = psutil.sensors_battery()
    if b is None:
        return "I can't read a battery on this machine."
    pct = round(b.percent)
    if b.power_plugged:
        return f"Battery is at {pct} percent and charging." if pct < 100 else "Battery is full and plugged in."
    if b.secsleft and b.secsleft > 0:
        return f"Battery is at {pct} percent, about {human_duration(b.secsleft)} left."
    return f"Battery is at {pct} percent."


SEARCH_DIRS = ["Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"]


def find_files(query: str, folder: str | None = None, limit: int = 10) -> str:
    home = Path.home()
    roots = [Path(folder).expanduser()] if folder else [home / d for d in SEARCH_DIRS]
    q = query.lower()
    hits: list[Path] = []
    deadline = time.time() + 8
    for root in roots:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith((".", "node_modules", "__pycache__"))]
            for f in filenames:
                if q in f.lower():
                    hits.append(Path(dirpath) / f)
            if len(hits) >= 200 or time.time() > deadline:
                break
    if not hits:
        return f"No files matching '{query}'."
    hits.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    return "\n".join(str(p) for p in hits[:limit])


def open_file(path: str) -> str:
    from owen.skills.files import resolve      # "Desktop\Owen Test" means the same here as for the file tools
    try:
        p = resolve(path)
    except (ValueError, PermissionError) as e:
        return f"I can't open that: {e}."
    if not p.exists():
        return f"{p} doesn't exist."
    os.startfile(str(p))
    return f"Opened {p.name}."


# ---------------------------------------------------------------- power
def power(action: str) -> str:
    a = action.lower()
    if a == "lock":
        import ctypes
        ctypes.windll.user32.LockWorkStation()
        return "Locked."
    cmds = {"shutdown": ["shutdown", "/s", "/t", "5"], "restart": ["shutdown", "/r", "/t", "5"],
            "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            "sign out": ["shutdown", "/l"]}
    if a not in cmds:
        return f"Unknown power action {action}."
    subprocess.Popen(cmds[a], creationflags=NO_WINDOW)
    return f"{a.capitalize()} in a few seconds."


# ---------------------------------------------------------------- registration
def setup(context: dict) -> list[Tool]:
    tasks = context.get("tasks")
    events = context.get("events")
    tools = [
        tool("open_app", "Open an application by name (e.g. Telegram, Chrome, VS Code, Settings).",
             {"name": {"type": "string"}}, describe=lambda a: f"open {a.get('name')}")(open_app),
        tool("find_app", "Check if an app is installed on this laptop, and under which name.",
             {"name": {"type": "string"}})(find_app),
        tool("close_app", "Close a running application by name.", {"name": {"type": "string"}},
             safety=Safety.NOTIFY, describe=lambda a: f"Closing {a.get('name')}")(close_app),
        tool("volume", "Change system volume. action: up, down, set, mute, unmute. amount is percent.",
             {"action": {"type": "string", "enum": ["up", "down", "set", "mute", "unmute"]},
              "amount": {"type": "integer"}})(volume),
        tool("media", "Media keys for whatever is playing: play, pause, next, previous, stop.",
             {"action": {"type": "string", "enum": ["play", "pause", "next", "previous", "stop"]}})(media),
        tool("battery", "Battery level and charging state.")(battery),
        tool("find_files", "Search the user's Desktop/Documents/Downloads/etc for files whose name contains query.",
             {"query": {"type": "string"}, "folder": {"type": "string"}})(find_files),
        tool("open_file", "Open a file with its default app.", {"path": {"type": "string"}},
             safety=Safety.NOTIFY, describe=lambda a: f"Opening {Path(a.get('path', '')).name}")(open_file),
        tool("power", "Shut down, restart, sleep, lock or sign out of the computer.",
             {"action": {"type": "string", "enum": ["shutdown", "restart", "sleep", "lock", "sign out"]}},
             safety=Safety.CONFIRM, describe=lambda a: f"{a.get('action')} the computer")(power),
    ]
    if tasks is not None:
        def set_timer(minutes: float = 0, seconds: float = 0, label: str = "") -> str:
            total = float(minutes) * 60 + float(seconds)
            if total <= 0:
                return "How long should the timer be?"
            tasks.add(total, label)
            what = f" to {label}" if label else ""
            return f"Okay, I'll remind you{what} in {human_duration(total)}."

        def list_timers() -> str:
            ts = tasks.list()
            if not ts:
                return "No timers running."
            return "; ".join(f"#{t.id} {t.label or 'timer'} in {human_duration(t.remaining())}" for t in ts)

        def cancel_timer(timer_id: int | None = None) -> str:
            n = tasks.cancel(timer_id)
            return f"Cancelled {n} timer{'s' * (n != 1)}." if n else "There was no timer to cancel."

        tools += [
            tool("set_timer", "Set a timer or reminder. Give minutes and/or seconds and an optional label.",
                 {"minutes": {"type": "number"}, "seconds": {"type": "number"},
                  "label": {"type": "string"}})(set_timer),
            tool("list_timers", "List running timers and reminders.")(list_timers),
            tool("cancel_timer", "Cancel a timer by id, or all timers if no id.",
                 {"timer_id": {"type": "integer"}})(cancel_timer),
        ]
    if events is not None:
        async def open_settings() -> str:
            await events.publish("open_settings")
            return "Opening the Control Center."

        tools.append(tool("open_settings", "Open Owen's own Control Center (settings window).")(open_settings))
    return tools
