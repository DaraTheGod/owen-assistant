"""Shell: run PowerShell commands.

Read-only commands on a small allow-list run straight away. Anything else is 🔴: Owen reads the exact
command aloud and waits for a spoken "yes".
"""
from __future__ import annotations

import asyncio
import re
import subprocess

from owen.core.safety import Safety
from owen.skills.base import Tool, tool
from owen.skills.system import NO_WINDOW

TIMEOUT_S = 30
MAX_OUT = 4000

# First word (lower-case) -> allowed. Only commands that read and never change anything.
READONLY = {
    "dir", "ls", "gci", "get-childitem", "get-date", "date", "ipconfig", "whoami", "hostname",
    "systeminfo", "tasklist", "get-process", "ps", "get-location", "pwd", "test-path",
    "get-content", "type", "cat", "get-volume", "get-netipaddress", "get-computerinfo",
    "where.exe", "get-command", "python", "node", "npm",
}
VERSION_ONLY = {"python", "node", "npm"}            # only "--version"
GIT_READONLY = {"status", "log", "diff", "branch", "remote", "show"}
FORBIDDEN = re.compile(r"[;&|<>`\r\n]|\$\(|\$\{")    # chaining, redirects, sub-expressions


def is_readonly(command: str) -> bool:
    cmd = (command or "").strip()
    if not cmd or FORBIDDEN.search(cmd):
        return False
    words = cmd.split()
    first = words[0].lower()
    if first == "git":
        return len(words) > 1 and words[1].lower() in GIT_READONLY
    if first in VERSION_ONLY:
        return words[1:] == ["--version"]
    return first in READONLY


def run(command: str, timeout: int = TIMEOUT_S) -> str:
    cmd = (command or "").strip()
    if not cmd:
        return "Which command should I run?"
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                           capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return f"The command was still running after {timeout} seconds, so I stopped it."
    out = (p.stdout or "").strip()
    err = (p.stderr or "").strip()
    text = out + (("\nErrors:\n" + err) if err else "")
    if len(text) > MAX_OUT:
        text = text[:MAX_OUT] + "\n... (cut)"
    return f"Exit code {p.returncode}.\n{text}" if text else f"Done, exit code {p.returncode}, no output."


def run_readonly(command: str) -> str:
    if not is_readonly(command):
        return ("That command isn't on my read-only list. Use run_command instead "
                "(it asks the user first).")
    return run(command)


def setup(context: dict) -> list[Tool]:
    async def ro_t(command: str) -> str:
        return await asyncio.to_thread(run_readonly, command)

    async def run_t(command: str) -> str:
        return await asyncio.to_thread(run, command)

    return [
        tool("run_readonly_command",
             "Run a read-only PowerShell command (dir, Get-ChildItem, Get-Date, ipconfig, whoami, tasklist, "
             "Get-Process, Test-Path, Get-Content, git status/log/diff/branch). No pipes or redirects.",
             {"command": {"type": "string"}})(ro_t),
        tool("run_command",
             "Run any PowerShell command. Always asks the user to confirm first; prefer run_readonly_command "
             "when the command only reads.",
             {"command": {"type": "string"}}, safety=Safety.CONFIRM,
             describe=lambda a: f"Run this command: {a.get('command')}")(run_t),
    ]
