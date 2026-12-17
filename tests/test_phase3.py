from __future__ import annotations

import asyncio
import shutil

import pytest

from owen.core import phrases
from owen.core.app import announce_text
from owen.core.events import EventBus
from owen.core.safety import Safety
from owen.core.tasks import TaskManager
from owen.llm.router import Match, Router
from owen.skills import _win, _projects, coding, dev, jobs as jobs_skill


@pytest.fixture
def events():
    return EventBus()


@pytest.fixture
def done_events(events):
    got: list[dict] = []

    async def on_done(**data):
        got.append(data)
    events.subscribe("task_done", on_done)
    return got


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


# ---- TaskManager ----

async def test_task_done_publishes(events, done_events):
    tm = TaskManager(events)

    async def work():
        return "all good\nmore"
    job = tm.start("Build", work)
    await job.task
    await settle()
    assert job.status == "done" and job.result.startswith("all good")
    assert done_events and done_events[0]["status"] == "done" and done_events[0]["id"] == job.id


async def test_task_failed(events, done_events):
    tm = TaskManager(events)

    async def work():
        raise RuntimeError("boom")
    job = tm.start("Build", work)
    await job.task
    await settle()
    assert job.status == "failed" and "boom" in job.result
    assert done_events[0]["status"] == "failed"


async def test_task_cancel_is_silent(events, done_events):
    tm = TaskManager(events)

    async def work():
        await asyncio.sleep(10)
        return "never"
    job = tm.start("Slow", work)
    await asyncio.sleep(0)
    assert tm.cancel() == 1
    try:
        await job.task  # _run swallows the cancellation and returns quietly
    except asyncio.CancelledError:
        pass
    await settle()
    assert job.status == "cancelled" and done_events == []


def test_announce_text():
    said = announce_text("The owen task", "done", "Changed 2 files\nlog")
    assert said.startswith("The owen task is done. Changed 2 files. ") and said.endswith(phrases.POOLS["summary"])
    assert announce_text("The owen task", "failed", "RuntimeError: x") == "The owen task failed. RuntimeError: x"
    assert announce_text("T", "cancelled", "") == "T was cancelled."


async def test_jobs_tools(events):
    tm = TaskManager(events)
    tools = {t.name: t for t in jobs_skill.make_tools(tm)}
    assert await tools["list_tasks"].run({}) == "No background tasks."

    async def work():
        await asyncio.sleep(10)
    job = tm.start("Slow", work)
    await asyncio.sleep(0)
    assert "#1 Slow: running" in await tools["list_tasks"].run({})
    assert "still running" in await tools["task_result"].run({"task_id": job.id})
    assert await tools["cancel_task"].run({"task_id": 1}) == "Cancelled Slow."
    assert await tools["cancel_task"].run({"task_id": 9}) == "There's no task #9."
    assert all(t.safety == Safety.AUTO for t in tools.values())


# ---- projects ----

@pytest.fixture
def proj_cfg(tmp_path, monkeypatch):
    for name in ("owen-assistant", "portfolio-site", "Budget App"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(_projects, "current", None)
    return {"coding": {"project_dirs": [str(tmp_path)]}}


@pytest.mark.parametrize("spoken, folder", [
    ("owen assistant", "owen-assistant"),
    ("my portfolio site project", "portfolio-site"),
    ("budget app", "Budget App"),
    ("portfolio", "portfolio-site"),
])
def test_find_project(proj_cfg, spoken, folder):
    assert _projects.find_project(spoken, proj_cfg).name == folder


def test_find_project_remembers_current(proj_cfg):
    assert _projects.find_project("nothing like this", proj_cfg) is None
    _projects.find_project("portfolio", proj_cfg)
    assert _projects.find_project(None, proj_cfg).name == "portfolio-site"


# ---- coding agent ----

async def test_code_task_missing_cli(proj_cfg, events, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(_win, "program_dirs", lambda: [])
    tools = {t.name: t for t in coding.make_tools(proj_cfg, TaskManager(events))}
    out = await tools["code_task"].run({"task": "fix it", "project": "owen assistant"})
    assert "isn't installed" in out and "npm install" in out
    assert tools["code_task"].safety == Safety.NOTIFY


async def test_code_task_runs_in_background(proj_cfg, events, done_events, monkeypatch):
    seen: dict = {}

    async def fake_run(cmd, cwd, stdin_text, timeout):
        seen.update(cmd=cmd, cwd=cwd, stdin=stdin_text)
        return 0, "edited main.py"

    async def fake_diff(path):
        return "Changed 1 file, 3 added."
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "code" else f"C:/bin/{name}.exe")
    monkeypatch.setattr(_win, "program_dirs", lambda: [])
    monkeypatch.setattr(coding, "run_process", fake_run)
    monkeypatch.setattr(coding, "diff_summary", fake_diff)
    cfg = {"coding": {**proj_cfg["coding"], "open_vscode": True}}
    tm = TaskManager(events)
    tools = {t.name: t for t in coding.make_tools(cfg, tm)}
    out = await tools["code_task"].run({"task": "fix the login bug", "project": "owen assistant"})
    assert out.startswith("On it: task #1 in owen-assistant")
    await tm.get(1).task
    await settle()
    assert seen["stdin"] == "fix the login bug"  # task via stdin, not the command line
    assert "fix the login bug" not in " ".join(seen["cmd"])
    assert seen["cwd"].name == "owen-assistant"
    assert done_events[0]["status"] == "done"
    assert done_events[0]["result"].startswith("Changed 1 file")


async def test_code_task_failure_reports(proj_cfg, events, done_events, monkeypatch):
    async def fake_run(cmd, cwd, stdin_text, timeout):
        return 2, "error: not logged in"

    async def fake_diff(path):
        return ""
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "code" else f"C:/bin/{name}.exe")
    monkeypatch.setattr(_win, "program_dirs", lambda: [])
    monkeypatch.setattr(coding, "run_process", fake_run)
    monkeypatch.setattr(coding, "diff_summary", fake_diff)
    tm = TaskManager(events)
    tools = {t.name: t for t in coding.make_tools(proj_cfg, tm)}
    await tools["code_task"].run({"task": "x", "project": "portfolio"})
    await tm.get(1).task
    await settle()
    assert done_events[0]["status"] == "failed" and "exit code 2" in done_events[0]["result"]


def test_aider_uses_task_file():
    name, cmd = coding.agent_command({"coding": {"agent": "aider"}})
    assert name == "aider" and "{task_file}" in cmd and "--no-auto-commits" in cmd


# ---- dev tools ----

def test_dev_tool_safety():
    tools = {t.name: t.safety for t in dev.make_tools({})}
    assert tools["git_push"] == Safety.CONFIRM
    assert tools["run_and_watch"] == Safety.CONFIRM
    assert tools["git_commit"] == Safety.NOTIFY
    assert tools["git_branch"] == Safety.NOTIFY
    assert tools["git_status"] == Safety.AUTO and tools["list_ports"] == Safety.AUTO


# ---- router ----

@pytest.mark.parametrize("text, expected", [
    ("open my owen project", Match("open_project", {"project": "owen"})),
    ("open the portfolio project in vs code", Match("open_project", {"project": "portfolio"})),
    ("open youtube", Match("open_website", {"site": "youtube"})),
])
def test_router_open_project(text, expected):
    assert Router().match(text) == expected


def test_programs_are_found_without_path_and_vscode_gets_the_folder(monkeypatch, tmp_path):
    """VS Code and Claude Code are often installed but not on PATH."""
    bin_dir = tmp_path / "VS Code" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "code.cmd").write_text("")
    (bin_dir.parent / "Code.exe").write_text("")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(_win, "program_dirs", lambda: [bin_dir])
    assert _win.find_program("code") == str(bin_dir / "code.cmd")
    assert _win.find_program("claude") is None
    started = []
    monkeypatch.setattr(coding.subprocess, "Popen", lambda args, **k: started.append(args))
    assert coding.open_in_vscode(tmp_path / "C# POS")
    assert started == [[str(bin_dir.parent / "Code.exe"), str(tmp_path / "C# POS")]]


def test_project_info_lists_the_real_commands(tmp_path):
    (tmp_path / ".env").write_text("KEY=secret")
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "package.json").write_text('{"scripts": {"dev": "vite", "test": "vitest run"}}')
    (tmp_path / "pom.xml").write_text("")
    text = _projects.about(tmp_path)
    assert "pom.xml" in text and "dev = vite" in text and "web/package.json are not installed" in text
    assert ".env" not in text and "secret" not in text


async def test_cancel_stops_the_server_behind_the_command(tmp_path):
    import sys

    import psutil
    (tmp_path / "server.py").write_text(
        "import os, time\nopen('pid.txt', 'w').write(str(os.getpid()))\ntime.sleep(60)\n")
    kept = {}

    class Jobs:
        id = 1

        def start(self, title, work):
            kept["job"] = asyncio.create_task(work())
            return self
    tools = {t.name: t for t in dev.make_tools({}, None, Jobs())}
    await tools["run_and_watch"].run({"command": f'"{sys.executable}" server.py', "project": str(tmp_path)})
    pid_file = tmp_path / "pid.txt"
    for _ in range(100):
        await asyncio.sleep(0.1)
        if pid_file.exists() and pid_file.read_text():
            break
    pid = int(pid_file.read_text())
    assert psutil.pid_exists(pid)
    kept["job"].cancel()
    await asyncio.gather(kept["job"], return_exceptions=True)
    psutil.wait_procs([p for p in psutil.process_iter() if p.pid == pid], timeout=5)
    assert not psutil.pid_exists(pid)


async def test_running_an_app_opens_its_page_when_it_is_up(tmp_path, monkeypatch):
    """A real little web server that prints nothing: found by the port it opens."""
    import sys

    from owen.skills import _servers
    (tmp_path / "index.html").write_text("<h1>hi</h1>")
    (tmp_path / "app.py").write_text(
        "import http.server as h\n"
        "class Q(h.SimpleHTTPRequestHandler):\n    def log_message(self, *a): pass\n"
        "h.ThreadingHTTPServer(('127.0.0.1', 0), Q).serve_forever()\n")
    shown, said = [], []
    monkeypatch.setattr(_servers, "show", shown.append)
    bus = EventBus()

    async def on_alert(text=""):
        said.append(text)
    bus.subscribe("alert", on_alert)
    jobs = TaskManager(bus)
    tools = {t.name: t for t in dev.make_tools({}, None, jobs)}
    await tools["run_and_watch"].run({"command": f'"{sys.executable}" app.py', "project": str(tmp_path)})
    job = jobs.list()[0]
    for _ in range(150):
        await asyncio.sleep(0.1)
        if said:
            break
    jobs.cancel()
    await asyncio.gather(job.task, return_exceptions=True)
    assert len(shown) == 1 and shown[0].startswith("http://localhost:")
    assert said == [f"{tmp_path.name} is running. I opened it in the browser."]


def test_only_this_laptops_addresses_are_read_from_output():
    from owen.skills import _servers
    text = "Local: \x1b[36mhttp://localhost:\x1b[1m5173\x1b[22m/ Network: http://192.168.1.5:5174 see https://evil.example:99"
    assert _servers.ports_in(text) == [5173]
