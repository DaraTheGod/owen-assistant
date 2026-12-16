from __future__ import annotations

import asyncio
import shutil

import pytest

from owen.core.app import announce_text
from owen.core.events import EventBus
from owen.core.safety import Safety
from owen.core.tasks import TaskManager
from owen.llm.router import Match, Router
from owen.skills import _projects, coding, dev, jobs as jobs_skill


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
    assert announce_text("The owen task", "done", "Changed 2 files\nlog") == \
        "The owen task is done. Changed 2 files. Want a summary?"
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
