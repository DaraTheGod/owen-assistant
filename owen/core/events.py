"""Tiny async pub/sub. Handlers may be sync or async; a failing handler never breaks the publisher."""
from __future__ import annotations

import asyncio
import inspect
import logging
from collections import defaultdict
from typing import Any, Callable

log = logging.getLogger(__name__)
Handler = Callable[..., Any]


class EventBus:
    def __init__(self) -> None:
        self._subs: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, topic: str, fn: Handler) -> Callable[[], None]:
        self._subs[topic].append(fn)
        return lambda: self._subs[topic].remove(fn) if fn in self._subs[topic] else None

    async def publish(self, topic: str, **data: Any) -> None:
        for fn in list(self._subs.get(topic, [])):
            try:
                out = fn(**data)
                if inspect.isawaitable(out):
                    await out
            except Exception:
                log.exception("event handler for %s failed", topic)

    def publish_soon(self, topic: str, **data: Any) -> None:
        """Fire-and-forget from inside a running loop."""
        asyncio.get_running_loop().create_task(self.publish(topic, **data))
