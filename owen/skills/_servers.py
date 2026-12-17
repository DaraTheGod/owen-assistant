"""Notice when a command Owen started turns out to be a local web server, and find its address."""
from __future__ import annotations

import http.client
import re
import subprocess
import webbrowser

from owen.skills import _win

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_URL = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\]):(\d{2,5})", re.I)


def ports_in(output: str) -> list[int]:
    """Ports of this laptop's own addresses in a program's output (never anybody else's address)."""
    return list(dict.fromkeys(int(p) for p in _URL.findall(_ANSI.sub("", output))))


def ports_of(pid: int) -> list[int]:
    """Ports the program, or anything it started, is listening on."""
    import psutil
    try:
        top = psutil.Process(pid)
        family = [top, *top.children(recursive=True)]
    except psutil.Error:
        return []
    out: list[int] = []
    for p in family:
        try:
            out += [c.laddr.port for c in p.net_connections(kind="tcp") if c.status == psutil.CONN_LISTEN]
        except psutil.Error:
            continue
    return list(dict.fromkeys(out))


def serves_pages(port: int) -> bool:
    """Does it answer like a web app? (Databases and debug ports don't.)"""
    con = http.client.HTTPConnection("localhost", port, timeout=10)
    try:
        con.request("GET", "/", headers={"Accept": "text/html"})
        r = con.getresponse()
        return r.status < 400 and "html" in (r.getheader("Content-Type") or "").lower() or 300 <= r.status < 400
    except (OSError, http.client.HTTPException):
        return False
    finally:
        con.close()


def find_page(pid: int, output: str) -> str | None:
    """The address of the web app this command serves, once it really answers."""
    mine = ports_of(pid)                                 # only what this command opened, not a page already running
    for port in [p for p in ports_in(output) if p in mine] + sorted(mine):
        if serves_pages(port):
            return f"http://localhost:{port}"
    return None


def show(url: str) -> None:
    chrome = _win.chrome_path()
    if chrome:
        subprocess.Popen([chrome, url])
    else:
        webbrowser.open(url)
