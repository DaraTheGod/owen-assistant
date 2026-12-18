"""Laptop control: display, quick settings, windows, "why is it slow", tidy-up, screenshots."""
from __future__ import annotations

import ctypes
import datetime as dt
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

import psutil

from owen.core.safety import Safety
from owen.skills import _input
from owen.skills.base import Tool, tool

log = logging.getLogger(__name__)
NO_WINDOW = 0x08000000

HOME = Path.home()
DOWNLOADS = HOME / "Downloads"
SHOTS = HOME / "Pictures" / "Screenshots"


def _ps(script: str, timeout: float = 20) -> subprocess.CompletedProcess:
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)


def _open_uri(uri: str) -> None:
    os.startfile(uri)  # noqa: S606 - fixed ms-settings URIs only


# ---------------------------------------------------------------- display
def brightness(level: int | None = None, change: int | None = None) -> str:
    """Set or nudge screen brightness (built-in display only)."""
    r = _ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness")
    try:
        now = int(r.stdout.strip().splitlines()[0])
    except (ValueError, IndexError):
        return "I can't control brightness on this screen (an external monitor needs its own buttons)."
    if level is None and change is None:
        return f"Brightness is {now} percent."
    new = max(0, min(100, int(level) if level is not None else now + int(change or 0)))
    r = _ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods)"
            f" | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1;Brightness={new}}}")
    return f"Brightness {new} percent." if r.returncode == 0 else "I couldn't change the brightness."


THEME_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def dark_mode(on: bool | None = None) -> str:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, THEME_KEY, 0,
                        winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
        light, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
        if on is None:
            on = bool(light)                     # toggle
        val = 0 if on else 1
        winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, val)
        winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, val)
    return "Dark mode on." if on else "Light mode on."


QUICK = {  # things Windows won't let a normal app flip silently: open the right page
    "wifi": ("ms-settings:network-wifi", "Wi-Fi"),
    "bluetooth": ("ms-settings:bluetooth", "Bluetooth"),
    "night light": ("ms-settings:nightlight", "Night light"),
    "do not disturb": ("ms-settings:notifications", "Do not disturb"),
    "airplane mode": ("ms-settings:network-airplanemode", "Airplane mode"),
    "display": ("ms-settings:display", "Display"),
    "updates": ("ms-settings:windowsupdate", "Windows Update"),
}


def quick_setting(name: str) -> str:
    key = name.lower().replace("-", " ").replace("wi fi", "wifi").strip()
    for k, (uri, label) in QUICK.items():
        if k in key or key in k:
            _open_uri(uri)
            return f"{label} settings are open; flip the switch there."
    return f"I don't know the setting {name!r}. I can open: {', '.join(QUICK)}."


# ---------------------------------------------------------------- windows
WINDOW_KEYS: dict[str, tuple[str, ...]] = {
    "left": ("win", "left"), "right": ("win", "right"),
    "maximize": ("win", "up"), "minimize": ("win", "down"),
    "switch": ("alt", "tab"), "desktop": ("win", "d"),
    "other monitor": ("win", "shift", "right"), "close": ("alt", "f4"),
}
WINDOW_ALIASES = {"snap left": "left", "snap right": "right", "max": "maximize", "min": "minimize",
                  "show desktop": "desktop", "next": "switch", "move to other monitor": "other monitor",
                  "other screen": "other monitor", "next monitor": "other monitor"}


def _window_of(app: str) -> tuple[int, str]:
    """The window of the named app (opened first if it isn't), else the one the user is looking at. (hwnd, name)"""
    from owen.skills import _apps, system
    if not app.strip():
        h = _input.target_window()
        found = next((w for w in _apps.open_windows() if w.hwnd == h), None)
        return h, _apps.label(found) if found else "The window"
    if found := _apps.find(app):
        return found[0].hwnd, _apps.label(found[0])
    said = system.open_app(_apps.clean_name(app))
    if said.startswith("I can't"):
        return 0, said
    end = time.monotonic() + 15
    while time.monotonic() < end:
        time.sleep(0.4)
        if found := _apps.find(app):
            time.sleep(0.6)                       # its window is there a moment before it can be moved
            return found[0].hwnd, _apps.label(found[0])
    return 0, f"{app} didn't open a window."


def _where(s: str) -> str:
    return {"full": "full screen", "center": "in the middle"}.get(s, "on the " + s.replace("-", " "))


def window(action: str, app: str = "") -> str:
    """Minimize, maximize / full screen, restore, close, or put a window in a half or a quarter of the screen."""
    from owen.skills import _layout
    a = action.lower().strip().replace("_", " ")
    a = WINDOW_ALIASES.get(a, a)
    if a in ("switch", "desktop", "other monitor"):
        if a != "desktop" and (h := _window_of(app)[0]):
            _input.focus_window(h)
            time.sleep(0.15)
        _input.hotkey(*WINDOW_KEYS[a])
        return "Done."
    if a in ("full screen", "fullscreen", "maximise", "bigger", "make it big"):
        a = "maximize"
    where = None if a in ("minimize", "maximize", "restore", "close") else _layout.spot(a)
    if a not in ("minimize", "maximize", "restore", "close") and not where:
        return ("I can minimize, maximize (full screen), restore or close a window, or put it on the left, right, top, "
                "bottom, in a corner (top left, bottom right, ...) or in the middle.")
    hwnd, name = _window_of(app)
    if not hwnd:
        return name
    if a == "close":
        ctypes.windll.user32.PostMessageW(hwnd, 0x10, 0, 0)     # like its X button: it may still ask to save
        return f"Closing {name}."
    if a == "minimize":
        _layout.show(hwnd, "minimize")
        return f"{name} is minimized."
    if a in ("maximize", "restore"):
        _layout.show(hwnd, a)
        _input.focus_window(hwnd)
        return f"{name} is {'full screen' if a == 'maximize' else 'back to its normal size'}."
    _layout.place(hwnd, where)
    _input.focus_window(hwnd)
    return f"{name} is {_where(where)}."


def arrange_windows(apps: list[str], places: list[str] | None = None) -> str:
    """Two to four apps next to each other: 2 = left | right, 3 = left | two on the right, 4 = the four corners."""
    from owen.skills import _layout
    apps = [a for a in apps if a and a.strip()][:4]
    if not apps:
        return "Sorry, which apps should I put next to each other?"
    spots = [_layout.spot(p) or "" for p in (places or [])]
    if len(spots) != len(apps) or not all(spots) or len(set(spots)) != len(spots):
        spots = _layout.LAYOUTS[len(apps)]
    found = [_window_of(a) for a in apps]
    if missing := [n for h, n in found if not h]:
        return " ".join(missing)
    _layout.arrange([h for h, _ in found], spots)
    for h, _ in reversed(found):
        _input.focus_window(h)
    parts = [f"{n} {_where(s)}" for (_, n), s in zip(found, spots)]
    return (", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0]) + "."


def swap_windows(first: str = "", second: str = "") -> str:
    """Two windows take each other's places. Without names: the two in front (e.g. left and right swap)."""
    from owen.skills import _apps, _layout
    if first and second:
        a, b = _window_of(first), _window_of(second)
    else:
        front = [w for w in _apps.open_windows()
                 if _layout.resizable(w.hwnd) and not ctypes.windll.user32.IsIconic(w.hwnd)]
        if first:
            a = _window_of(first)
            other = next((w for w in front if w.hwnd != a[0]), None)
            b = (other.hwnd, _apps.label(other)) if other else (0, "I can't find another window to swap with.")
        elif len(front) >= 2:
            a, b = (front[0].hwnd, _apps.label(front[0])), (front[1].hwnd, _apps.label(front[1]))
        else:
            return "I can't swap: only one window is open."
    if not a[0] or not b[0]:
        return a[1] if not a[0] else b[1]
    _layout.swap(a[0], b[0])
    return f"Swapped: {a[1]} is {_where(_layout.where_is(a[0]))}, {b[1]} {_where(_layout.where_is(b[0]))}."


# ---------------------------------------------------------------- health
def _top(n: int = 5) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    procs = list(psutil.process_iter(["name", "memory_info"]))
    for p in procs:
        try:
            p.cpu_percent(None)
        except psutil.Error:
            pass
    time.sleep(1.0)
    cpu: dict[str, float] = {}
    mem: dict[str, float] = {}
    for p in procs:
        try:
            name = (p.info["name"] or "?").removesuffix(".exe")
            if name in ("System Idle Process", "Idle"):
                continue
            cpu[name] = cpu.get(name, 0) + p.cpu_percent(None) / psutil.cpu_count()
            mi = p.info["memory_info"]
            mem[name] = mem.get(name, 0) + (mi.rss if mi else 0) / 2**30
        except psutil.Error:
            continue
    top_cpu = sorted(cpu.items(), key=lambda x: -x[1])[:n]
    top_mem = sorted(mem.items(), key=lambda x: -x[1])[:n]
    return top_cpu, top_mem


def why_slow() -> str:
    total_cpu = psutil.cpu_percent(interval=0.5)
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(str(Path.home().anchor or "C:\\"))
    top_cpu, top_mem = _top()
    parts = [f"CPU is at {total_cpu:.0f} percent, memory {vm.percent:.0f} percent used "
             f"({vm.available / 2**30:.1f} GB free), disk {disk.percent:.0f} percent full."]
    busy = [f"{n} {c:.0f}%" for n, c in top_cpu if c >= 3]
    if busy:
        parts.append("Busiest on CPU: " + ", ".join(busy) + ".")
    parts.append("Most memory: " + ", ".join(f"{n} {g:.1f} GB" for n, g in top_mem[:3]) + ".")
    worst = []
    if total_cpu > 80:
        worst.append("the CPU is maxed out")
    if vm.percent > 85:
        worst.append("memory is nearly full")
    if disk.percent > 90:
        worst.append("the disk is almost full")
    if worst:
        parts.append("Main problem: " + " and ".join(worst) + ".")
    else:
        parts.append("Nothing looks overloaded right now.")
    if top_mem:
        parts.append(f"I can close {top_mem[0][0]} if you want; just say 'close {top_mem[0][0]}'.")
    return " ".join(parts)


# ---------------------------------------------------------------- files
KINDS = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".svg"},
    "Videos": {".mp4", ".mkv", ".mov", ".avi", ".webm"},
    "Music": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".md", ".pptx", ".ppt",
                  ".xls", ".xlsx", ".csv"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Installers": {".exe", ".msi"},
    "Code": {".py", ".js", ".ts", ".json", ".html", ".css", ".java", ".ipynb"},
}


def sort_folder(folder: Path = DOWNLOADS) -> dict[str, int]:
    """Move loose files into kind sub-folders. Never deletes; never overwrites."""
    moved: dict[str, int] = {}
    if not folder.is_dir():
        return moved
    for f in folder.iterdir():
        if not f.is_file() or f.suffix.lower() in (".crdownload", ".part", ".tmp"):
            continue
        kind = next((k for k, exts in KINDS.items() if f.suffix.lower() in exts), None)
        if not kind:
            continue
        dest_dir = folder / kind
        dest_dir.mkdir(exist_ok=True)
        dest = dest_dir / f.name
        i = 1
        while dest.exists():
            dest = dest_dir / f"{f.stem} ({i}){f.suffix}"
            i += 1
        shutil.move(str(f), str(dest))
        moved[kind] = moved.get(kind, 0) + 1
    return moved


def large_files(folder: Path = HOME, n: int = 5, min_mb: int = 100) -> list[tuple[Path, float]]:
    found: list[tuple[Path, float]] = []
    skip = {"AppData", ".venv", "node_modules", ".git", "$Recycle.Bin"}
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
        for name in files:
            p = Path(root) / name
            try:
                mb = p.stat().st_size / 2**20
            except OSError:
                continue
            if mb >= min_mb:
                found.append((p, mb))
    return sorted(found, key=lambda x: -x[1])[:n]


def screenshot(folder: Path = SHOTS) -> Path | None:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"Owen {dt.datetime.now():%Y-%m-%d %H-%M-%S}.png"
    script = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
              "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen;"
              "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
              "$g=[System.Drawing.Graphics]::FromImage($bmp);"
              "$g.CopyFromScreen($b.Left,$b.Top,0,0,$bmp.Size);"
              f"$bmp.Save('{path}',[System.Drawing.Imaging.ImageFormat]::Png)")
    r = _ps(script)
    return path if r.returncode == 0 and path.exists() else None


# ---------------------------------------------------------------- setup
def setup(context: dict) -> list[Tool]:
    import asyncio

    async def t_brightness(level: int | None = None, change: int | None = None) -> str:
        return await asyncio.to_thread(brightness, level, change)

    async def t_dark(on: bool | None = None) -> str:
        return await asyncio.to_thread(dark_mode, on)

    async def t_quick(name: str) -> str:
        return await asyncio.to_thread(quick_setting, name)

    async def t_window(action: str, app: str = "") -> str:
        return await asyncio.to_thread(window, action, app)

    async def t_arrange(apps: list[str], places: list[str] | None = None) -> str:
        return await asyncio.to_thread(arrange_windows, apps, places)

    async def t_swap(first: str = "", second: str = "") -> str:
        return await asyncio.to_thread(swap_windows, first, second)

    async def t_slow() -> str:
        return await asyncio.to_thread(why_slow)

    async def t_sort(folder: str | None = None) -> str:
        moved = await asyncio.to_thread(sort_folder, Path(folder) if folder else DOWNLOADS)
        if not moved:
            return "Nothing to sort."
        return "Sorted: " + ", ".join(f"{n} into {k}" for k, n in moved.items()) + ". Nothing was deleted."

    async def t_large(folder: str | None = None) -> str:
        found = await asyncio.to_thread(large_files, Path(folder) if folder else HOME)
        if not found:
            return "No files over 100 MB."
        return "Biggest files: " + "; ".join(f"{p.name} ({mb / 1024:.1f} GB)" if mb > 1024
                                             else f"{p.name} ({mb:.0f} MB)" for p, mb in found) + "."

    async def t_recycle() -> str:
        r = await asyncio.to_thread(_ps, "Clear-RecycleBin -Force -ErrorAction SilentlyContinue")
        return "Recycle bin emptied." if r.returncode == 0 else "I couldn't empty the recycle bin."

    async def t_shot() -> str:
        path = await asyncio.to_thread(screenshot)
        return f"Screenshot saved to {path}." if path else "The screenshot failed."

    async def t_record() -> str:
        _input.hotkey("win", "alt", "r")         # Xbox Game Bar recorder toggle
        return "Toggled screen recording (Game Bar). Say it again to stop."

    return [
        tool("brightness", "Get, set (level 0-100) or nudge (change +/-) the screen brightness.",
             {"level": {"type": "integer"}, "change": {"type": "integer"}})(t_brightness),
        tool("dark_mode", "Turn Windows dark mode on/off (omit 'on' to toggle).",
             {"on": {"type": "boolean"}})(t_dark),
        tool("quick_setting", "Open the switch for wifi, bluetooth, night light, do not disturb, "
             "airplane mode, display or updates.",
             {"name": {"type": "string"}})(t_quick),
        tool("window", "Place one window: minimize, maximize (= full screen), restore, close, or put it on the left / right / "
             "top / bottom half, in a corner (top left, top right, bottom left, bottom right) or in the middle; also "
             "switch, desktop, other monitor. app = which app (it is opened first if needed); empty = the one in front.",
             {"action": {"type": "string"}, "app": {"type": "string"}}, safety=Safety.NOTIFY,
             describe=lambda a: f"Window: {a.get('action', '')} {a.get('app', '')}".strip() + ".")(t_window),
        tool("arrange_windows", "Put 2 to 4 apps next to each other on the screen (split screen), in the order named: "
             "2 = left and right, 3 = left plus two on the right, 4 = the four corners. places (optional, one per app) "
             "chooses: left, right, top, bottom, top left, top right, bottom left, bottom right. Apps not open are opened.",
             {"apps": {"type": "array", "items": {"type": "string"}},
              "places": {"type": "array", "items": {"type": "string"}}}, safety=Safety.NOTIFY,
             describe=lambda a: "Arranging " + ", ".join(a.get("apps") or []) + ".")(t_arrange),
        tool("swap_windows", "Two windows trade places (left <-> right, or any two). No names = the two windows in front.",
             {"first": {"type": "string"}, "second": {"type": "string"}}, safety=Safety.NOTIFY,
             describe=lambda a: "Swapping the windows.")(t_swap),
        tool("why_is_laptop_slow", "Check CPU, memory, disk and the heaviest programs.")(t_slow),
        tool("sort_downloads", "Tidy a folder (default Downloads) into kind sub-folders. Moves only.",
             {"folder": {"type": "string"}}, safety=Safety.NOTIFY,
             describe=lambda a: "Sorting your Downloads into folders; nothing gets deleted.")(t_sort),
        tool("large_files", "Find the biggest files (over 100 MB) under a folder (default home).",
             {"folder": {"type": "string"}})(t_large),
        tool("empty_recycle_bin", "Permanently empty the recycle bin.", safety=Safety.CONFIRM,
             describe=lambda a: "Permanently empty the recycle bin.")(t_recycle),
        tool("screenshot", "Take a screenshot of all screens into Pictures/Screenshots.")(t_shot),
        tool("screen_record", "Start or stop a screen recording with Game Bar.",
             safety=Safety.NOTIFY, describe=lambda a: "Toggling screen recording.")(t_record),
    ]
