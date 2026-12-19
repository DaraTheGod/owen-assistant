"""Comment-preserving writers for config.yaml and .env.

The in-memory config has ${ENV} values expanded (it contains secrets), so it is
never dumped back to disk. Instead these helpers edit single scalar lines in the
raw text, keeping comments, ordering and ${ENV} references untouched.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml

_KEY = re.compile(r"^(?P<indent>\s*)(?P<key>[A-Za-z0-9_\-]+)\s*:(?P<rest>.*)$")


def _fmt(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return str(value)
    s = str(value)
    if s == "" or re.search(r"[:#'\"{}\[\],&*!|>%@`]|^\s|\s$", s) or s.lower() in {
        "true", "false", "yes", "no", "null", "on", "off"
    } or re.fullmatch(r"[-+]?[0-9.]+", s):
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return s


def _split_comment(rest: str) -> tuple[str, str]:
    """Split ' value  # comment' into (value, '  # comment'), quote-aware."""
    quote = None
    for i, ch in enumerate(rest):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (i == 0 or rest[i - 1].isspace()):
            j = i
            while j > 0 and rest[j - 1].isspace():
                j -= 1
            return rest[:j], rest[j:]
    return rest.rstrip(), ""


def set_yaml_scalar(text: str, path: list[str], value: Any) -> str:
    """Return text with the scalar at `path` (e.g. ["voice", "ptt_hotkey"]) replaced.

    Raises KeyError if the key is missing, ValueError if it holds an ${ENV} reference
    or is not a scalar.
    """
    lines = text.splitlines(keepends=True)
    depth, parent_indent, child_indent = 0, -1, None
    for i in range(len(lines)):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = _KEY.match(line.rstrip("\r\n"))
        if not m:
            continue
        indent = len(m["indent"])
        if indent <= parent_indent:
            break  # left the parent block without finding the key
        if child_indent is None:
            child_indent = indent
        if indent != child_indent or m["key"] != path[depth]:
            continue  # deeper nesting, or a sibling key
        if depth < len(path) - 1:
            depth, parent_indent, child_indent = depth + 1, indent, None
            continue
        value_part, comment = _split_comment(m["rest"])
        if not value_part.strip():
            raise ValueError(f"{'.'.join(path)} is not a scalar")
        if "${" in value_part or "${" in str(value):
            raise ValueError(f"{'.'.join(path)} references an environment variable; edit .env instead")
        eol = line[len(line.rstrip("\r\n")):]
        lines[i] = f"{m['indent']}{m['key']}: {_fmt(value)}{comment}{eol}"
        return "".join(lines)
    raise KeyError(".".join(path))


def _find_block(lines: list[str], path: list[str]) -> tuple[int, int]:
    """(line, indent) of the mapping `path` (e.g. ["llm", "routes"]) in the raw lines. KeyError if missing."""
    depth, parent_indent, child_indent = 0, -1, None
    for i, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = _KEY.match(line.rstrip("\r\n"))
        if not m:
            continue
        indent = len(m["indent"])
        if indent <= parent_indent:
            break
        if child_indent is None:
            child_indent = indent
        if indent != child_indent or m["key"] != path[depth]:
            continue
        if _split_comment(m["rest"])[0].strip():
            break                                   # a value, not a section
        if depth == len(path) - 1:
            return i, indent
        depth, parent_indent, child_indent = depth + 1, indent, None
    raise KeyError(".".join(path))


def add_yaml_scalar(text: str, path: list[str], value: Any) -> str:
    """Add `key: value` at the end of its section (an installed config.yaml from before a new setting), at any
    depth (ui.captions_you, llm.routes.control). Raises KeyError when the section itself is missing."""
    if len(path) < 2:
        raise KeyError(".".join(path))
    lines = text.splitlines(keepends=True)
    eol = "\r\n" if text.count("\r\n") > text.count("\n") / 2 else "\n"
    start, own = _find_block(lines, path[:-1])
    indent, last = " " * (own + 2), start
    for i in range(start + 1, len(lines)):
        ln = lines[i].rstrip("\r\n")
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        lead = len(ln) - len(ln.lstrip())
        if lead <= own:
            break                                   # the section ended
        if last == start:
            indent = ln[:lead]
        last = i
    if not lines[last].endswith(("\n", "\r")):
        lines[last] += eol
    lines.insert(last + 1, f"{indent}{path[-1]}: {_fmt(value)}{eol}")
    return "".join(lines)


def put_yaml_section(text: str, parent: list[str], name: str, values: dict[str, str]) -> str:
    """Add or replace the mapping `name` inside `parent` (e.g. llm.providers.deepseek), keeping everything else.
    `values` are raw YAML (already formatted). KeyError when `parent` is missing."""
    lines = text.splitlines(keepends=True)
    eol = "\r\n" if text.count("\r\n") > text.count("\n") / 2 else "\n"
    start, own = _find_block(lines, parent)
    child, end, mine, mine_end = None, start, None, None
    for i in range(start + 1, len(lines)):
        ln = lines[i].rstrip("\r\n")
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        lead = len(ln) - len(ln.lstrip())
        if lead <= own:
            break                                   # the parent ended
        child = lead if child is None else child
        if mine is not None and mine_end is None and lead <= child:
            mine_end = i                            # the next sibling after ours
        m = _KEY.match(ln)
        if lead == child and m and m["key"] == name:
            mine = i
        end = i
    child = own + 2 if child is None else child
    pad = " " * child
    block = [f"{pad}{name}:{eol}"] + [f"{pad}  {k}: {v}{eol}" for k, v in values.items()]
    if mine is not None:
        stop = mine_end if mine_end is not None else end + 1
        while stop > mine + 1 and not lines[stop - 1].strip():
            stop -= 1                               # keep the blank lines after it
        lines[mine:stop] = block
    else:
        if not lines[end].endswith(("\n", "\r")):
            lines[end] += eol
        lines[end + 1:end + 1] = block
    return "".join(lines)


def save_yaml_values(file: Path, changes: dict[tuple[str, ...], Any]) -> None:
    text = file.read_text(encoding="utf-8")
    for path, value in changes.items():
        try:
            text = set_yaml_scalar(text, list(path), value)
        except KeyError:
            text = add_yaml_scalar(text, list(path), value)   # a setting newer than this config.yaml
    file.write_text(text, encoding="utf-8")


LOCAL_HEADER = "# Your own settings, read on top of config.yaml. Git-ignored: never in the public repo.\n"


def save_local_values(file: Path, changes: dict[tuple[str, ...], Any]) -> None:
    """Save into config.local.yaml: only what differs from config.yaml, any section, the file made when missing.
    It holds raw values (never the expanded in-memory config), so writing it whole is safe."""
    data = (yaml.safe_load(file.read_text(encoding="utf-8")) or {}) if file.exists() else {}
    for path, value in changes.items():
        node = data
        for key in path[:-1]:
            if not isinstance(node.get(key), dict):
                node[key] = {}
            node = node[key]
        node[path[-1]] = value
    file.write_text(LOCAL_HEADER + yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def env_is_set(file: Path, name: str) -> bool:
    """True if `name` has a non-empty value in .env. Never returns the value."""
    if file.exists():
        for line in file.read_text(encoding="utf-8").splitlines():
            m = _ENV_LINE.match(line)
            if m and m.group(1) == name:
                return bool(line.split("=", 1)[1].strip().strip("'\""))
    return False


def set_env_value(file: Path, name: str, value: str) -> None:
    """Set NAME=value in .env (adds it if missing) and in os.environ."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError("bad variable name")
    if "\n" in value or "\r" in value:
        raise ValueError("value must be one line")
    lines = file.read_text(encoding="utf-8").splitlines() if file.exists() else []
    new = f"{name}={value}"
    for i, line in enumerate(lines):
        m = _ENV_LINE.match(line)
        if m and m.group(1) == name:
            lines[i] = new
            break
    else:
        lines.append(new)
    file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ[name] = value
