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


class AppPage(Page):
    """The YouTube app: its window keeps the name 'YouTube' after a search and while a video plays
    (2026-12-18: a search that worked was taken for a failure and the song was played in Chrome)."""
    HOME = [("Some music video 3 minutes", "https://www.youtube.com/watch?v=hhhhhhhhhhh")]

    def __init__(self) -> None:
        super().__init__()
        self.searched = False

    def all(self, hwnd, prop, value):
        if value == "video-title":
            pairs = self.URLS if self.searched else self.HOME
            return [El(self, "link", n, u) for n, u in pairs]
        return super().all(hwnd, prop, value)

    def press(self, el):
        if el.kind == "button":
            self.searched = True
        return True                                  # the title stays "YouTube"


def test_the_youtube_app_is_used_even_when_its_title_stays_the_same(page, monkeypatch):
    app = AppPage()
    monkeypatch.setattr(_youtube, "_all", app.all)
    monkeypatch.setattr(_youtube, "_press", app.press)
    monkeypatch.setattr(_youtube, "_value", app.value)
    monkeypatch.setattr(_youtube._input, "window_title", lambda h: app.title)
    clock = iter(range(0, 10000))
    monkeypatch.setattr(_youtube.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(web, "http_get", lambda *a, **k: '"videoId":"bbbbbbbbbbb"')
    opened = []
    monkeypatch.setattr(web, "open_in_chrome", opened.append)
    assert web.play_on_youtube("Jar of Love") == "Playing Jar of Love live."
    assert opened == [] and app.text == "Jar of Love"


def test_leaving_the_app_for_chrome_is_said(page, monkeypatch):
    page.box = False
    clock = iter(range(0, 10000, 5))
    monkeypatch.setattr(_youtube.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(web._win, "is_browser_tab", lambda title: False)
    monkeypatch.setattr(web, "http_get", lambda *a, **k: '"videoId":"bbbbbbbbbbb"')
    monkeypatch.setattr(web, "open_in_chrome", lambda url: None)
    assert "because the YouTube app didn't take the search" in web.play_on_youtube("Jar of Love")


def test_a_result_name_is_cut_to_its_title():
    assert _youtube.link_title("Jar of Love live by Someone 1,234 views 4 minutes") == "Jar of Love live"
    assert _youtube.link_title("Jar of Love live 4 minutes") == "Jar of Love live"
    assert _youtube.link_title("Hello") == "Hello"


def test_the_ad_skipper_watches_the_window_with_the_ad(monkeypatch):
    from owen.skills import _ads
    monkeypatch.setattr(_ads, "showing", lambda h: h == 22)
    import owen.skills._input as inp
    import owen.skills._win as win
    monkeypatch.setattr(inp, "target_window", lambda: 11)
    monkeypatch.setattr(inp, "window_title", lambda h: "YouTube")
    monkeypatch.setattr(win, "windows", lambda: [(11, "YouTube"), (22, "Jar of Love - YouTube - Google Chrome"),
                                                 (33, "Notes - Notepad")])
    assert _ads.video_window() == 22                 # the app is in front, but the ad plays in the Chrome tab
    monkeypatch.setattr(_ads, "showing", lambda h: False)
    assert _ads.video_window() == 11
    monkeypatch.setattr(inp, "target_window", lambda: 0)
    monkeypatch.setattr(win, "windows", lambda: [(33, "Notes - Notepad")])
    assert _ads.video_window() == 0                  # no YouTube open (2026-12-18: this crashed the ad skipper)


def test_video_id():
    assert _youtube.video_id("https://www.youtube.com/watch?v=E8sQ9ubtuE8&list=RD") == "E8sQ9ubtuE8"
    assert _youtube.video_id("https://www.youtube.com/@someone") == "" == _youtube.video_id("")
