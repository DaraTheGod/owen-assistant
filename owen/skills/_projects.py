"""Find a code project folder by spoken name, and remember the one in use."""
from __future__ import annotations

import difflib
import json
import re
from pathlib import Path

DEFAULT_DIRS = ["~/Projects", "~/source/repos", "~/Documents/GitHub", "~/code", "~/dev"]
current: Path | None = None  # last project Owen worked on; dev tools default to it


def roots(cfg: dict) -> list[Path]:
    dirs = (cfg.get("coding") or {}).get("project_dirs") or DEFAULT_DIRS
    out = []
    for d in dirs:
        p = Path(str(d)).expanduser()
        if p.is_dir():
            out.append(p)
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def find_project(name: str | None, cfg: dict) -> Path | None:
    """Exact path, else the closest folder name under the project dirs, else the current project."""
    global current
    if not name or not name.strip():
        return current
    raw = name.strip().strip('"')
    p = Path(raw).expanduser()
    if p.is_absolute() and p.is_dir():
        current = p
        return p
    want = _norm(re.sub(r"\b(my|the|project|repo|folder)\b", " ", raw.lower()))
    if not want:
        return current
    candidates: dict[str, Path] = {}
    for root in roots(cfg):
        if _norm(root.name) == want:
            candidates.setdefault(want, root)
        for child in root.iterdir():
            if child.is_dir() and not child.name.startswith("."):
                candidates.setdefault(_norm(child.name), child)
    if want in candidates:
        current = candidates[want]
        return current
    near = difflib.get_close_matches(want, list(candidates), n=1, cutoff=0.6)
    if not near:
        near = [k for k in candidates if want in k or k in want][:1]
    if near:
        current = candidates[near[0]]
        return current
    return None


def about(path: Path) -> str:
    """What is in a project's top folder and the commands it defines itself, so nobody has to guess them."""
    try:
        items = sorted(path.iterdir(), key=lambda q: q.name.lower())
    except OSError:
        return f"I can't read {path.name}."
    files = [q.name for q in items if q.is_file() and not q.name.lower().startswith(".env")]
    dirs = [q.name for q in items if q.is_dir() and not q.name.startswith(".")]
    out = [f"{path.name}. Files: {', '.join(files[:40]) or 'none'}. Folders: {', '.join(dirs[:30]) or 'none'}."]
    for folder in [path, *(path / d for d in dirs[:30] if d != "node_modules")]:
        try:
            scripts = json.loads((folder / "package.json").read_text("utf-8-sig")).get("scripts") or {}
        except (OSError, ValueError, AttributeError):
            continue
        where = "package.json" if folder == path else f"{folder.name}/package.json"
        out.append(f"Scripts in {where}: " + (", ".join(f"{k} = {str(v)[:80]}" for k, v in list(scripts.items())[:15])
                                              or "none") + ".")
        if not (folder / "node_modules").is_dir():
            out.append(f"Packages for {where} are not installed yet.")
    return "\n".join(out)
