"""Tool plug-in base. Skills are modules in skills/ that expose a TOOLS list."""
from __future__ import annotations

import asyncio
import importlib
import inspect
import logging
import pkgutil
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from owen.core.safety import Safety

log = logging.getLogger(__name__)


# Plain functions of these modules talk to Windows and take a moment: they run on a thread, so Owen can go on listening.
THREADED = {"owen.skills.web", "owen.skills.system", "owen.skills._ads", "owen.skills.search"}


def _on_thread(fn: Callable[..., Any], args: dict) -> Any:
    try:
        import comtypes
        comtypes.CoInitialize()                   # needed once per thread for the volume and the screen
    except Exception:  # noqa: BLE001
        pass
    return fn(**args)


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict                      # JSON schema for the arguments
    fn: Callable[..., Any]                # sync or async; returns something str()-able
    safety: Safety = Safety.AUTO
    # Builds the sentence read aloud for notify/confirm, e.g. "Send 'hi' to Mum on Telegram".
    describe: Callable[[dict], str] | None = None
    essential: bool = True
    extra: dict = field(default_factory=dict)

    def schema(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description, "parameters": self.parameters}}

    def summary(self, args: dict) -> str:
        if self.describe:
            return self.describe(args)
        return f"{self.name} with {args}"

    def log_summary(self, args: dict) -> str:
        """What goes into data/actions.log: a redacted line if the tool sets extra['log'] (no message text)."""
        redact = self.extra.get("log")
        return redact(args) if redact else self.summary(args)

    async def run(self, args: dict) -> Any:
        if getattr(self.fn, "__module__", "") in THREADED and not inspect.iscoroutinefunction(self.fn):
            return await asyncio.to_thread(_on_thread, self.fn, args)
        result = self.fn(**args)
        if inspect.isawaitable(result):
            result = await result
        return result


def tool(name: str, description: str, parameters: dict | None = None,
         safety: Safety = Safety.AUTO, describe: Callable[[dict], str] | None = None,
         log: Callable[[dict], str] | None = None):
    """Decorator: @tool("get_time", "Current local time") def get_time(): ..."""
    schema = parameters or {}
    if schema.get("type") != "object":  # shorthand: a dict of properties, all optional
        schema = {"type": "object", "properties": schema, "required": []}

    def wrap(fn: Callable[..., Any | Awaitable[Any]]) -> Tool:
        return Tool(name, description, schema, fn, safety, describe,
                    extra={"log": log} if log else {})
    return wrap


class ToolRegistry:
    def __init__(self) -> None:
        self.tools: dict[str, Tool] = {}

    def add(self, t: Tool) -> None:
        self.tools[t.name] = t

    def get(self, name: str) -> Tool | None:
        return self.tools.get(name)

    def schemas(self) -> list[dict]:
        return [t.schema() for t in self.tools.values()]

    def discover(self, package: str = "owen.skills", context: dict | None = None) -> None:
        """Import every skills/*.py. A module exposes TOOLS (list) or setup(context) -> list."""
        pkg = importlib.import_module(package)
        for info in pkgutil.iter_modules(pkg.__path__):
            if info.name.startswith("_") or info.name == "base":
                continue
            try:
                mod = importlib.import_module(f"{package}.{info.name}")
                tools = mod.setup(context or {}) if hasattr(mod, "setup") else getattr(mod, "TOOLS", [])
                for t in tools:
                    self.add(t)
            except Exception:
                log.exception("skill %s failed to load", info.name)
