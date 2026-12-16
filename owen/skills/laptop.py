"""Laptop control: display, quick settings, windows, "why is it slow", tidy-up, screenshots."""
from __future__ import annotations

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


def window(action: str) -> str:
    a = action.lower().strip()
    a = WINDOW_ALIASES.get(a, a)
    keys = WINDOW_KEYS.get(a)
    if not keys:
        return f"Window actions I know: {', '.join(WINDOW_KEYS)}."
    if a not in ("desktop",):
        hwnd = _input.target_window()
        if hwnd:
            _input.focus_window(hwnd)
            time.sleep(0.15)
    _input.hotkey(*keys)
    return "Done."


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

    async def t_window(action: str) -> str:
        return await asyncio.to_thread(window, action)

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
        tool("window", "Act on the current window: left, right, maximize, minimize, switch, desktop, "
             "other monitor, close.", {"action": {"type": "string"}}, safety=Safety.NOTIFY,
             describe=lambda a: f"Window: {a.get('action', '')}.")(t_window),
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
