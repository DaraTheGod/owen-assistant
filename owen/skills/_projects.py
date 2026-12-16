"""Find a code project folder by spoken name, and remember the one in use."""
from __future__ import annotations

import difflib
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
