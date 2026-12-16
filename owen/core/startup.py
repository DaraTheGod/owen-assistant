"""Windows helpers: start at login, single instance."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path

from owen.core.config import ROOT

SHORTCUT_NAME = "Owen.lnk"
_mutex_handle = None


def startup_folder() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def install_startup() -> Path:
    """Create a Startup-folder shortcut that runs Owen with pythonw.exe (no console)."""
    if getattr(sys, "frozen", False):  # installed Owen.exe
        target, main_arg = Path(sys.executable), ""
    else:
        target = Path(sys.executable).with_name("pythonw.exe")
        if not target.exists():
            target = Path(sys.executable)
        main_arg = '"' + str(ROOT / "main.py") + '"'
    link = startup_folder() / SHORTCUT_NAME
    script = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:J_LINK);"
        "$s.TargetPath=$env:J_TARGET;"
        "$s.Arguments=[string]$env:J_MAIN;"
        "$s.WorkingDirectory=$env:J_DIR;"
        "$s.Description='Owen voice assistant';"
        "$s.Save()"
    )
    env = dict(os.environ, J_LINK=str(link), J_TARGET=str(target),
               J_MAIN=main_arg, J_DIR=str(ROOT))
    subprocess.run(["powershell", "-NoProfile", "-Command", script], env=env, check=True)
    return link


def remove_startup() -> bool:
    link = startup_folder() / SHORTCUT_NAME
    if link.exists():
        link.unlink()
        return True
    return False


def acquire_single_instance(name: str = "Local\\OwenVoiceAssistant") -> bool:
    """True if no other Owen is running. Keeps the mutex for the process lifetime."""
    global _mutex_handle
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    _mutex_handle = kernel32.CreateMutexW(None, False, name)
    ERROR_ALREADY_EXISTS = 183
    return ctypes.get_last_error() != ERROR_ALREADY_EXISTS
