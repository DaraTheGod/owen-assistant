"""Coding: open a project in VS Code and hand a task to a coding agent CLI in the background.

The agent may edit files but never commits or pushes; Owen reports what changed when it ends."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from owen.core.safety import Safety
from owen.skills import _projects, _win
from owen.skills.base import Tool, tool

log = logging.getLogger(__name__)
NO_WINDOW = 0x08000000

# The task goes in through stdin or a temp file, never on the command line (no shell quoting surprises).
AGENTS: dict[str, list[str]] = {
    # acceptEdits: may edit files, may not run shell commands
    "claude": ["claude", "-p", "--permission-mode", "acceptEdits"],
    # no auto-commits, no shell commands
    "aider": ["aider", "--yes-always", "--no-auto-commits", "--no-suggest-shell-commands",
              "--message-file", "{task_file}"],
}
INSTALL_HINT = {
    "claude": "Install it with: npm install -g @anthropic-ai/claude-code, then run claude once to sign in.",
    "aider": "Install it with: pip install aider-install, then aider-install.",
}


def agent_command(cfg: dict) -> tuple[str, list[str]]:
    coding = cfg.get("coding") or {}
    name = str(coding.get("agent") or "claude").lower()
    cmd = coding.get("command") or AGENTS.get(name) or AGENTS["claude"]
    return name, [str(c) for c in cmd]


async def run_process(cmd: list[str], cwd: Path, stdin_text: str | None, timeout: float) -> tuple[int, str]:
    """Run a program without a console window; return (exit code, combined output)."""
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=str(cwd), stdin=asyncio.subprocess.PIPE if stdin_text is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        creationflags=NO_WINDOW if os.name == "nt" else 0)
    try:
        out, _ = await asyncio.wait_for(
            proc.communicate(stdin_text.encode("utf-8") if stdin_text is not None else None), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        _win.stop_tree(proc.pid)
        await proc.wait()
        raise
    return proc.returncode or 0, out.decode("utf-8", errors="replace")


async def diff_summary(path: Path) -> str:
    """One line like 'Changed 3 files: +20 -5.' from git, or '' outside a git repo."""
    if not (path / ".git").exists() or not shutil.which("git"):
        return ""
    try:
        code, out = await run_process(["git", "diff", "--shortstat"], path, None, 20)
        _, untracked = await run_process(["git", "ls-files", "--others", "--exclude-standard"], path, None, 20)
    except Exception:
        return ""
    new = len([ln for ln in untracked.splitlines() if ln.strip()])
    parts = []
    if code == 0 and out.strip():
        parts.append(out.strip().replace(" changed", "").replace("insertions(+)", "added")
                     .replace("insertion(+)", "added").replace("deletions(-)", "removed")
                     .replace("deletion(-)", "removed"))
    if new:
        parts.append(f"{new} new file{'s' if new != 1 else ''}")
    return ("Changed " + ", ".join(parts) + ".") if parts else "No files changed."


def open_in_vscode(path: Path) -> bool:
    exe = _win.find_program("code")
    if not exe:
        return False
    app = Path(exe).parent.parent / "Code.exe"       # the real program: no .cmd quoting trouble with odd folder names
    if app.is_file():
        exe = str(app)
    subprocess.Popen([exe, str(path)], creationflags=NO_WINDOW if os.name == "nt" else 0)
    return True


def make_tools(cfg: dict, jobs) -> list[Tool]:
    coding = cfg.get("coding") or {}
    timeout = float(coding.get("timeout_minutes", 30)) * 60

    def where(project: str | None) -> Path | str:
        path = _projects.find_project(project, cfg)
        if path:
            return path
        if project:
            return (f"I couldn't find a project called {project}. "
                    "Add its parent folder to coding.project_dirs in Settings.")
        return "Which project? Tell me its folder name."

    def open_project(project: str) -> str:
        path = where(project)
        if isinstance(path, str):
            return path
        if open_in_vscode(path):
            return f"Opened {path.name} in VS Code."
        os.startfile(str(path))  # type: ignore[attr-defined]
        return f"I couldn't find VS Code, so I opened the {path.name} folder instead."

    async def code_task(task: str, project: str | None = None) -> str:
        path = where(project)
        if isinstance(path, str):
            return path
        if jobs is None:
            return "Background tasks aren't available."
        name, cmd = agent_command(cfg)
        if not _win.find_program(cmd[0]):
            return f"The {name} coding agent isn't installed. {INSTALL_HINT.get(name, '')}".strip()
        if coding.get("open_vscode", True):
            open_in_vscode(path)

        async def work() -> str:
            stdin_text, task_file = task, None
            args = list(cmd)
            if any("{task_file}" in a for a in args):
                fd, task_file = tempfile.mkstemp(suffix=".txt", prefix="owen-task-")
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(task)
                args = [a.replace("{task_file}", task_file) for a in args]
                stdin_text = None
            args[0] = _win.find_program(args[0]) or args[0]
            try:
                code, out = await run_process(args, path, stdin_text, timeout)
            except asyncio.TimeoutError:
                raise RuntimeError(f"the coding agent took longer than {int(timeout // 60)} minutes") from None
            finally:
                if task_file:
                    Path(task_file).unlink(missing_ok=True)
            summary = await diff_summary(path) or ("Finished." if code == 0 else "")
            tail = out.strip()[-1500:]
            if code != 0:
                raise RuntimeError(f"exit code {code}. {tail[-200:]}")
            return f"{summary}\n{tail}".strip()

        title = f"The {path.name} task"
        job = jobs.start(title, work)
        return f"On it: task #{job.id} in {path.name}. I'll tell you when it's done."

    return [
        tool("open_project", "Open a code project folder in VS Code by name.",
             {"project": {"type": "string", "description": "Project folder name, e.g. 'owen' or 'portfolio'"}},
             describe=lambda a: f"open the {a.get('project')} project")(open_project),
        tool("code_task",
             "Hand a coding job (fix a bug, a failing test, add a feature, refactor) to the coding agent. "
             "It runs in the background in the project folder, edits files, never commits; Owen announces when done.",
             {"type": "object", "properties": {
                 "task": {"type": "string", "description": "What to do, in full sentences, including any error text"},
                 "project": {"type": "string", "description": "Project folder name; omit for the current project"}},
              "required": ["task"]},
             safety=Safety.NOTIFY,
             describe=lambda a: f"Sending a coding task to {a.get('project') or 'the current project'}")(code_task),
    ]


def setup(context: dict) -> list[Tool]:
    return make_tools(context.get("cfg") or {}, context.get("jobs"))
