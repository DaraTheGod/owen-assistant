"""Research the user can watch: Owen's own Chrome window searches, opens a result, scrolls, goes back, opens the next one.

It doesn't use the mouse or the keyboard, so the user can go on working and other jobs can use them. The pages are also
fetched directly at the same time (see search.py), so nobody waits for the show; what the window reads is added to it.
DuckDuckGo, because Google answers an automated browser with a "are you a robot" page."""
from __future__ import annotations

import asyncio
import logging
import urllib.parse
from typing import Any

log = logging.getLogger(__name__)
SEARCH = "https://duckduckgo.com/?q="
PAGE_SECONDS = 7.0
TEXT = 12000

SCROLL = """async (screens) => {
  const steps = Math.round(16 * screens), by = innerHeight / 16;
  for (let i = 0; i < steps; i++) { window.scrollBy(0, by); await new Promise(r => setTimeout(r, 35)); }
}"""
POINT = """(url) => {
  const host = new URL(url).hostname;
  const links = [...document.querySelectorAll('a[href]')];
  const a = links.find(l => l.href === url) || links.find(l => l.hostname === host && l.offsetHeight);
  if (!a) return false;
  a.scrollIntoView({block: 'center', behavior: 'smooth'});
  a.style.outline = '3px solid #ff9d2e'; a.style.borderRadius = '6px';
  return true;
}"""


class Walk:
    def __init__(self, browser: Any, topic: str) -> None:
        self.browser, self.topic = browser, topic
        self.todo: asyncio.Queue[str] = asyncio.Queue()
        self.texts: dict[str, str] = {}           # url -> what the window read there
        self.page: Any = None
        self.home = False                         # the results are on screen
        self._stop = asyncio.Event()
        self._job: asyncio.Task | None = None

    def start(self) -> None:
        self._job = asyncio.create_task(self._run())

    def add(self, urls: list[str]) -> None:
        for u in urls:
            if not u.lower().split("?")[0].endswith(".pdf"):      # the window can't show much of those
                self.todo.put_nowait(u)

    async def finish(self) -> None:
        """The answer is there: let the page on screen finish, then close the window."""
        self._stop.set()
        if self._job:
            try:
                await asyncio.wait_for(asyncio.shield(self._job), 4)
            except (Exception, asyncio.CancelledError):  # noqa: BLE001
                self._job.cancel()
                await asyncio.gather(self._job, return_exceptions=True)
        page, self.page = self.page, None
        if page is not None:
            try:
                await asyncio.wait_for(page.close(), 4)
            except Exception:  # noqa: BLE001 - closed by the user
                pass

    async def _run(self) -> None:
        try:
            self.page = await self.browser.window()
            await self._go(SEARCH + urllib.parse.quote_plus(self.topic))
            results = SEARCH + urllib.parse.quote_plus(self.topic)
            self.home = True
            while not self._stop.is_set():
                nxt = asyncio.ensure_future(self.todo.get())
                end = asyncio.ensure_future(self._stop.wait())
                await asyncio.wait({nxt, end}, return_when=asyncio.FIRST_COMPLETED)
                end.cancel()
                if not nxt.done():
                    nxt.cancel()
                    return
                await self._visit(nxt.result(), results)
        except Exception as e:  # noqa: BLE001 - the research itself goes on without the window
            log.info("no visible browser: %s", type(e).__name__)

    async def _go(self, url: str) -> bool:
        try:
            await asyncio.wait_for(self.page.goto(url, wait_until="domcontentloaded"), PAGE_SECONDS)
            return True
        except Exception as e:  # noqa: BLE001 - slow or broken site: the next one
            log.info("page skipped: %s", type(e).__name__)
            return False

    async def _visit(self, url: str, results: str) -> None:
        if not self.home and not await self._go(results):     # back to the results, like a person
            return
        self.home = False
        try:
            if await self.page.evaluate(POINT, url):
                await asyncio.sleep(0.55)
        except Exception:  # noqa: BLE001
            pass
        if self._stop.is_set() or not await self._go(url):
            return
        try:
            self.texts[url] = " ".join((await self.page.inner_text("body")).split(" "))[:TEXT]
            await asyncio.wait_for(self.page.evaluate(SCROLL, 2.2), 4)
        except Exception:  # noqa: BLE001
            pass
