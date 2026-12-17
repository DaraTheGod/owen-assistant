"""Phase 7: everyday skills - reminders, search, laptop, briefing, modes, documents, calendar, dev."""
from __future__ import annotations

import datetime as dt
import zipfile

from owen.llm.router import Router
from owen.skills import briefing, dev, documents, laptop, modes, search
from owen.skills import calendar as cal
from owen.skills.todo import TodoStore, fire_due, parse_when, say_time, split_reminder
from tests.conftest import FakeLLM, reply

NOW = dt.datetime(2026, 12, 17, 10, 0)  # a Thursday


class FakeEvents:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def publish(self, kind: str, **kw) -> None:
        self.calls.append((kind, kw))


# --- reminders and to-dos -------------------------------------------------

def test_parse_when_relative_and_days() -> None:
    assert parse_when("in 10 minutes", NOW) == NOW + dt.timedelta(minutes=10)
    assert parse_when("in half an hour", NOW) == NOW + dt.timedelta(minutes=30)
    assert parse_when("tomorrow at 8", NOW) == dt.datetime(2026, 12, 18, 8, 0)
    assert parse_when("tomorrow", NOW) == dt.datetime(2026, 12, 18, 9, 0)
    assert parse_when("2026-12-18 08:00", NOW) == dt.datetime(2026, 12, 18, 8, 0)
    assert parse_when("at 8", NOW) == dt.datetime(2026, 12, 17, 20, 0)  # 8 AM passed, so 8 PM today
    assert parse_when("5pm", NOW) == dt.datetime(2026, 12, 17, 17, 0)
    assert parse_when("thursday", NOW).date() == dt.date(2026, 12, 24)  # never today
    assert parse_when("whenever", NOW) is None


def test_split_reminder_and_say_time() -> None:
    assert split_reminder("remind me tomorrow at 8 to call mom") == ("call mom", "tomorrow at 8")
    assert say_time(dt.datetime(2026, 12, 18, 8, 0), NOW) == "tomorrow at 8 AM"


def test_reminder_survives_restart(tmp_path) -> None:
    db = tmp_path / "todo.db"
    TodoStore(db).add_reminder("call mom", dt.datetime(2026, 12, 18, 8, 0))
    again = TodoStore(db)
    assert [(t, w) for _, t, w in again.reminders()] == [("call mom", dt.datetime(2026, 12, 18, 8, 0))]


def test_todos_complete(tmp_path) -> None:
    store = TodoStore(tmp_path / "todo.db")
    store.add_todo("buy milk")
    store.add_todo("pay rent")
    assert store.complete("milk") == "buy milk"
    assert [t for _, t, _ in store.todos()] == ["pay rent"]
    assert store.complete("nothing like this") is None


async def test_fire_due_marks_and_flags_late(tmp_path) -> None:
    store = TodoStore(tmp_path / "todo.db")
    store.add_reminder("call mom", NOW - dt.timedelta(hours=2))
    store.add_reminder("later", NOW + dt.timedelta(hours=2))
    events = FakeEvents()
    assert await fire_due(store, events, NOW) == 1
    kind, kw = events.calls[0]
    assert kind == "reminder" and kw["label"].startswith("call mom (this was due")
    assert await fire_due(store, events, NOW) == 0  # not fired twice
    assert [t for _, t, _ in store.reminders()] == ["later"]


# --- search --------------------------------------------------------------

async def test_search_never_guesses(monkeypatch) -> None:
    def boom(q, pages=3):
        raise OSError("offline")
    monkeypatch.setattr(search, "gather", boom)
    assert "won't guess" in await search.answer(None, "who won")
    monkeypatch.setattr(search, "gather", lambda q, pages=3: ([], []))
    assert await search.answer(None, "who won") == "I couldn't find anything on that, and I won't guess."


def test_search_helpers() -> None:
    assert search.site_name("https://www.bbc.com/news/x") == "bbc.com"
    text = search.page_text("<html><script>x=1</script><p>Hello</p><p>world</p></html>", 100)
    assert "Hello" in text and "x=1" not in text


# --- laptop --------------------------------------------------------------

def test_sort_folder(tmp_path) -> None:
    for name in ("a.jpg", "b.pdf", "c.unknownext", "d.crdownload"):
        (tmp_path / name).write_text("x")
    (tmp_path / "Images").mkdir()
    (tmp_path / "Images" / "a.jpg").write_text("old")
    counts = laptop.sort_folder(tmp_path)
    assert counts == {"Images": 1, "Documents": 1}
    assert (tmp_path / "Images" / "a (1).jpg").exists()
    assert (tmp_path / "Documents" / "b.pdf").exists()
    assert (tmp_path / "c.unknownext").exists() and (tmp_path / "d.crdownload").exists()


def test_window_aliases() -> None:
    assert laptop.WINDOW_ALIASES["snap left"] == "left"


# --- modes ---------------------------------------------------------------

def test_tone_and_quiet() -> None:
    try:
        assert modes.set_tone("brief") == "Okay, brief mode."
        assert "brief" in modes.tone_line()
        assert modes.set_tone("pirate").startswith("I know these tones")
        assert modes.set_tone("normal") == "Back to my normal tone."
        assert modes.tone_line() == ""
        modes.STATE.focus = True
        assert modes.STATE.quiet
    finally:
        modes.STATE.tone, modes.STATE.focus, modes.STATE.gaming = "normal", False, False
    assert not modes.STATE.quiet


# --- briefing ------------------------------------------------------------

def test_greeting() -> None:
    g = briefing.greeting(dt.datetime(2026, 12, 17, 8, 0), "sir")
    assert "sir" in g and g.endswith("It's Thursday, December 17, 8:00 AM.")
    assert len({briefing.greeting(dt.datetime(2026, 12, 17, 15, 0)) for _ in range(20)}) > 1


def test_parse_headlines() -> None:
    xml = "<rss><channel><item><title>A</title></item><item><title>B</title></item></channel></rss>"
    assert briefing.parse_headlines(xml, 3) == ["A", "B"]
    assert briefing.parse_headlines("not xml <", 3) == []


async def test_build_briefing(tmp_path, monkeypatch) -> None:
    store = TodoStore(tmp_path / "todo.db")
    store.add_todo("buy milk")
    store.add_reminder("call mom", dt.datetime(2026, 12, 17, 16, 0))
    monkeypatch.setattr(briefing.web, "weather", lambda *a, **k: "It's 30 degrees and sunny.")
    monkeypatch.setattr(briefing, "headlines", lambda *a, **k: ["Rain due", "Markets up"])
    monkeypatch.setattr(briefing.cal, "today_events", lambda *a, **k: [("9:00 AM", "Standup")])
    ctx = {"cfg": {"skills": {}, "assistant": {}}, "todo_store": store}
    text = await briefing.build_briefing(ctx, dt.datetime(2026, 12, 17, 8, 0))
    assert "It's Thursday, December 17, 8:00 AM." in text
    for part in ("30 degrees", "Standup", "call mom", "buy milk", "Rain due"):
        assert part in text


# --- documents -----------------------------------------------------------

def test_youtube_id() -> None:
    for url in ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ",
                "https://youtube.com/shorts/dQw4w9WgXcQ", "https://www.youtube.com/embed/dQw4w9WgXcQ"):
        assert documents.youtube_id(url) == "dQw4w9WgXcQ"
    assert documents.youtube_id("https://example.com") is None


def test_captions() -> None:
    html = ('"captionTracks":[{"baseUrl":"https://yt/fr","languageCode":"fr"},'
            '{"baseUrl":"https://yt/en","languageCode":"en"}]')
    assert "yt/en" in documents.caption_url(html)
    assert documents.caption_url("no captions here") is None
    xml = '<transcript><text start="0">Hello &amp;amp; welcome</text><text start="1">to Owen</text></transcript>'
    out = documents.parse_timedtext(xml)
    assert "Hello & welcome" in out and "to Owen" in out


def test_docx_text(tmp_path) -> None:
    path = tmp_path / "a.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml",
                   '<w:document xmlns:w="x"><w:body><w:p><w:r><w:t>Hello doc</w:t></w:r></w:p></w:body></w:document>')
    assert "Hello doc" in documents.docx_text(path)


async def test_summarize_ask_translate(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(documents, "LAST", {"title": "", "text": ""})
    assert (await documents.ask(None, "what?")).startswith("I haven't read a document yet")
    f = tmp_path / "notes.txt"
    f.write_text("Owen is a voice assistant.", encoding="utf-8")
    assert "Owen is a voice assistant." in await documents.summarize(None, str(f))
    assert documents.LAST["text"]
    assert await documents.translate(None, "hello", "French") == "I need the language model to translate."


# --- calendar ------------------------------------------------------------

ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART:20261201T090000
SUMMARY:Standup
RRULE:FREQ=WEEKLY;BYDAY=TH
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261217
SUMMARY:Holiday
END:VEVENT
BEGIN:VEVENT
DTSTART:20261218T140000
SUMMARY:Dentist
END:VEVENT
END:VCALENDAR
"""


def test_calendar_events() -> None:
    assert len(cal.parse_events(ICS)) == 3
    today = cal.events_on(ICS, dt.date(2026, 12, 17))
    assert ("9:00 AM", "Standup") in today and ("", "Holiday") in today
    assert cal.events_on(ICS, dt.date(2026, 12, 16)) == []
    assert cal.say_events([]) == "Nothing on your calendar today."
    assert "Standup at 9:00 AM" in cal.say_events(today)


def test_calendar_misc() -> None:
    assert cal.today_events({"skills": {"calendar_ics": "${CALENDAR_ICS}"}}) is None
    assert cal.today_events({"skills": {}}) is None
    url = cal.add_event_url("Lunch", dt.datetime(2026, 12, 18, 12, 0))
    assert url.startswith("https://calendar.google.com/calendar/render?action=TEMPLATE&text=Lunch")
    assert "20261218T120000" in url


# --- dev -----------------------------------------------------------------

async def test_docker_missing(monkeypatch) -> None:
    monkeypatch.setattr(dev.shutil, "which", lambda name: None)
    tools = {t.name: t for t in dev.make_tools({}, llm=None)}
    assert await tools["docker_status"].run({}) == "Docker isn't installed."


async def test_explain_output() -> None:
    llm = FakeLLM(reply("The test imports a missing module."))
    assert await dev.explain_output(llm, "pytest", "ModuleNotFoundError") == "The test imports a missing module."
    assert await dev.explain_output(FakeLLM(reply("")), "pytest", "x") == "I couldn't work out why it failed."


# --- router --------------------------------------------------------------

def test_router_phase7_rules() -> None:
    assert Router().match("good morning").tool == "briefing"
    m = Router().match("remind me tomorrow at 8 to call mom")
    assert m.tool == "remind_me" and m.args["text"] == "call mom"


async def test_summary_reads_the_whole_page_in_front(monkeypatch) -> None:
    from owen.skills import _reader
    monkeypatch.setattr(documents, "LAST", {"title": "", "text": ""})
    monkeypatch.setattr(_reader, "read_front", lambda: ("Long article", "word " * 20000 + "THE END"))
    await documents.summarize(None, "")
    assert documents.LAST["title"] == "Long article" and documents.LAST["text"].endswith("THE END")


class SearchLLM:
    """Fake model with a fake web search."""

    def __init__(self, *replies: str) -> None:
        self.replies, self.asked, self.calls = list(replies), [], []

    async def web_search(self, q, n=8):
        self.asked.append(q)
        return [(q, f"https://www.{len(q)}.com/x", "excerpt about " + q), ("same", "https://same.com", "shared")]

    async def chat(self, route, messages, **kw):
        from types import SimpleNamespace as N
        self.calls.append((route, messages))
        return N(message=N(content=self.replies.pop(0)))


async def test_research_reads_several_searches(monkeypatch) -> None:
    monkeypatch.setattr(documents, "LAST", {"title": "", "text": ""})

    def get(url, timeout=0):
        if "same" in url:
            return "<p>" + "full page " * 50 + "</p>"
        raise OSError("blocked")
    monkeypatch.setattr(search.web, "http_get", get)
    llm = SearchLLM("1. cheap phones\n- best phones 2026", "Here is the answer.")
    assert await search.research(llm, "which phone") == "Here is the answer."
    assert llm.asked == ["which phone", "cheap phones", "best phones 2026"]
    assert llm.calls[-1][0] == "reading"
    text = documents.LAST["text"]
    assert text.count("<source") == 1 and "shared" in text and "full page" in text     # short excerpts alone are dropped


async def test_look_up_uses_the_search_and_never_guesses(monkeypatch) -> None:
    monkeypatch.setattr(search.web, "http_get", lambda url, timeout=0: "<p>" + "news " * 100 + "</p>")
    llm = SearchLLM("They won, says same.com.")
    assert await search.answer(llm, "who won") == "They won, says same.com."

    async def broken(q, n=8):
        raise RuntimeError("over budget")
    llm = SearchLLM()
    llm.web_search = broken
    monkeypatch.setattr(search, "gather", lambda q, pages=3: ([], []))
    assert "won't guess" in await search.answer(llm, "who won")
