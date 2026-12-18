"""YouTube without keyboard or mouse: the search box is filled, never typed into; the right result is started."""
from __future__ import annotations

from types import SimpleNamespace as N

import pytest

from owen.skills import _youtube, web


class El:
    def __init__(self, page, kind="", name="", url="", control=50005):
        self.page, self.kind, self.CurrentName, self.url, self.CurrentControlType = page, kind, name, url, control


class Page:
    """A YouTube window: home page until somebody searches."""
    URLS = [("Ad for shoes 30 seconds", "https://www.googleadservices.com/x"), ("Jar of Love lyric 3 minutes", "https://www.youtube.com/watch?v=aaaaaaaaaaa&list=1"),
            ("Jar of Love live 4 minutes", "https://www.youtube.com/watch?v=bbbbbbbbbbb")]

    def __init__(self) -> None:
        self.title, self.text, self.box = "YouTube", "", True

    def all(self, hwnd, prop, value):
        if value == "video-title":
            return [El(self, "link", n, u) for n, u in self.URLS] if "Jar" in self.title else []
        if not self.box:
            return []
        if "Button" in value:
            return [El(self, "button")]
        return [El(self, "frame", control=50026), El(self, "box", control=50003)]

    def press(self, el):
        self.title = f"{self.text} - YouTube" if el.kind == "button" else el.CurrentName.rsplit(" ", 2)[0] + " - YouTube"
        return True

    def value(self, el):
        return N(SetValue=lambda t: setattr(self, "text", t), CurrentValue=el.url)


@pytest.fixture
def page(monkeypatch):
    p = Page()
    monkeypatch.setattr(_youtube, "_all", p.all)
    monkeypatch.setattr(_youtube, "_press", p.press)
    monkeypatch.setattr(_youtube, "_value", p.value)
    monkeypatch.setattr(_youtube._input, "window_title", lambda h: p.title)
    monkeypatch.setattr(_youtube._ads, "player", lambda h: object())
    monkeypatch.setattr(_youtube._ads, "showing", lambda h: False)
    monkeypatch.setattr(_youtube._ads, "watch", lambda: None)
    monkeypatch.setattr(_youtube, "window", lambda: 7)
    monkeypatch.setattr(_youtube.time, "sleep", lambda s: None)
    monkeypatch.setattr(web._win, "focus", lambda h: True)

    def never(*a, **k):
        raise AssertionError("the keyboard was used")
    for name in ("hotkey", "tap", "type_text"):
        monkeypatch.setattr(_youtube._input, name, never)
    return p


def test_the_chosen_video_is_started_not_the_ad(page, monkeypatch):
    monkeypatch.setattr(web, "http_get", lambda *a, **k: '"videoId":"bbbbbbbbbbb"')
    assert web.play_on_youtube("Jar of Love") == "Playing Jar of Love live."
    monkeypatch.setattr(web, "http_get", lambda *a, **k: "")
    assert web.play_on_youtube("Jar of Love") == "Playing Jar of Love lyric."


def test_an_ad_in_front_is_told(page, monkeypatch):
    monkeypatch.setattr(web, "http_get", lambda *a, **k: "")
    monkeypatch.setattr(_youtube._ads, "showing", lambda h: True)
    assert "An ad comes first" in web.play_on_youtube("Jar of Love")


def test_searching_plays_nothing(page):
    assert "results" in web.search_youtube("Jar of Love") and page.title == "Jar of Love - YouTube"


def test_without_a_search_box_the_video_is_opened_by_its_address(page, monkeypatch):
    """Never again: Ctrl+A and letters on a page whose search box doesn't have the cursor."""
    opened = []
    page.box = False
    clock = iter(range(0, 10000, 5))
    monkeypatch.setattr(_youtube.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(web, "http_get", lambda *a, **k: '"videoId":"bbbbbbbbbbb"')
    monkeypatch.setattr(web, "open_in_chrome", opened.append)
    web.play_on_youtube("Jar of Love")
    assert opened == ["https://www.youtube.com/watch?v=bbbbbbbbbbb"]


def test_video_id():
    assert _youtube.video_id("https://www.youtube.com/watch?v=E8sQ9ubtuE8&list=RD") == "E8sQ9ubtuE8"
    assert _youtube.video_id("https://www.youtube.com/@someone") == "" == _youtube.video_id("")
