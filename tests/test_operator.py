"""The look-act-check loop (owen/skills/_operator.py) with a fake screen, fake hands and a fake model."""
from __future__ import annotations

import json

import pytest

from owen.skills import _operator
from owen.skills._operator import Control, Operator, Stop, View, operate
from owen.skills.base import ToolRegistry, tool
from tests.conftest import FakeLLM, call, reply

BUTTON, EDIT, DOC, TEXT = 50000, 50004, 50030, 50020


class Screen:
    """A tiny fake app: `views` are shown in order, the last one stays."""

    def __init__(self, *views: View) -> None:
        self.views = list(views)
        self.n = 0

    def __call__(self) -> View:
        v = self.views[min(self.n, len(self.views) - 1)]
        self.n += 1
        return v


class FakeHands:
    def __init__(self, focused: Control | None = None) -> None:
        self.log: list[tuple] = []
        self.focus = focused

    cover = ""                                    # name of a widget lying on top of everything

    def reach(self, view, pos, c):
        return (None, self.cover) if self.cover else (pos, "")

    def use(self, c, focus_only):
        self.log.append(("focus" if focus_only else "invoke", c.name))
        return c.el is not None

    def hover(self, view, x, y):
        self.log.append(("hover", x, y))
        return ""

    def drag(self, view, start, end, hold=""):
        self.log.append(("drag", start, end) + ((hold,) if hold else ()))
        return ""

    def stroke(self, view, points, hold=""):
        self.log.append(("stroke", tuple(points), hold))
        return ""

    def window(self, view, action):
        self.log.append(("window", action))
        return ""

    def click(self, view, x, y, button="left", double=False):
        self.log.append(("click", x, y))
        return ""

    def type(self, view, text, clear):
        self.log.append(("type", text, clear))
        return ""

    def press(self, view, keys):
        self.log.append(("press", *keys))
        return ""

    def scroll(self, view, x, y, clicks):
        self.log.append(("scroll", clicks))
        return ""

    def focused(self):
        return self.focus


def view(*controls: Control, title: str = "App", process: str = "app.exe", scale: float = 1.0) -> View:
    return View(7, title, process, (100, 50, 1100, 850), scale, list(controls), "aW1n", (1000, 800))


def edit(name: str = "", **kw) -> Control:
    return Control(EDIT, name, (200, 60, 400, 80), **kw)


@pytest.fixture(autouse=True)
def logged(monkeypatch):
    seen: list[tuple] = []
    monkeypatch.setattr(_operator, "log_action", lambda level, tool_, what, outcome, **k:
                        seen.append((level.value, what, outcome)))
    return seen


def op(llm, screen, hands, goal="do it", asked=None, answer=True) -> Operator:
    async def confirm(summary: str) -> bool:
        if asked is not None:
            asked.append(summary)
        return answer
    return Operator({"llm": llm, "tools": ToolRegistry(), "confirm": confirm}, goal,
                    hands=hands, look=screen, settle_fn=lambda: None)


def finish(text="Done.", ok=True):
    return call("finish", {"success": ok, "summary": text})


async def test_searches_in_any_language_without_word_lists():
    """The field's name is Khmer; nothing in the code knows the word."""
    hands = FakeHands(edit(focused=True))
    llm = FakeLLM(call("type_text", {"n": 1, "text": "Cambodia", "field": "search", "submit": True, "effect": "none"}),
                  finish("Here are the results for Cambodia."))
    asked: list = []
    out = await op(llm, Screen(view(edit("ស្វែងរក")), view(edit("ស្វែងរក", value="Cambodia"))), hands, asked=asked).run()
    assert out == "Here are the results for Cambodia."
    assert hands.log == [("click", 300, 70), ("type", "Cambodia", True), ("press", "enter")]
    assert asked == [] and llm.calls[0][0] == "control"


async def test_letters_pressed_together_are_refused():
    """'s+l+e+e+p' as one chord loses the second e; the model is sent to type_text."""
    hands = FakeHands()
    llm = FakeLLM(call("press_keys", {"keys": "s+l+e+e+p", "effect": "none"}),
                  call("press_keys", {"keys": "ctrl+shift+s", "effect": "none"}), finish())
    await op(llm, Screen(view(edit("Name"))), hands).run()
    assert hands.log == [("press", "ctrl", "shift", "s")]
    assert any("use type_text" in str(m.get("content")) for m in llm.calls[1][1] if m.get("role") == "tool")


async def test_model_gets_picture_and_controls_and_old_pictures_are_dropped():
    llm = FakeLLM(call("wait", {"seconds": 0}), finish())
    await op(llm, Screen(view(edit("Name", value="Dara"))), FakeHands()).run()
    first = llm.calls[0][1][-1]["content"]
    assert "1. edit 'Name'" in first[0]["text"] and "'Dara'" in first[0]["text"]
    assert first[1]["image_url"]["url"].startswith("data:image/jpeg")
    pictures = [m for m in llm.calls[1][1] if isinstance(m["content"], list)]
    assert len(pictures) == 1


async def test_finish_must_look_at_the_result_first():
    both = {"content": "", "tool_calls": [
        {"id": "1", "function": {"name": "click", "arguments": json.dumps({"n": 1, "effect": "none"})}},
        {"id": "2", "function": {"name": "finish", "arguments": json.dumps({"success": True, "summary": "Did it"})}}]}
    llm = FakeLLM(both, finish("It really opened."))
    out = await op(llm, Screen(view(Control(BUTTON, "Open", (100, 50, 140, 70)))), FakeHands()).run()
    assert out == "It really opened." and len(llm.calls) == 2


async def test_never_types_when_no_text_field_has_focus():
    """The old bug: Ctrl+A and letters went to the page itself."""
    page = Control(DOC, "YouTube", (0, 0, 9, 9), focused=True, readonly=True)
    hands = FakeHands(page)
    llm = FakeLLM(call("type_text", {"text": "Cambodia", "field": "search", "effect": "none"}), finish("no", ok=False))
    await op(llm, Screen(view(edit("x"))), hands).run()
    assert not [e for e in hands.log if e[0] in ("type", "press")]
    assert "no text field has the focus" in llm.calls[1][1][-2]["content"]


async def test_sending_needs_yes_even_if_the_model_says_no_effect(logged):
    for process, field, effect in (("telegram.exe", "other", "none"), ("app.exe", "message", "none"),
                                   ("app.exe", "other", "sends")):
        hands, asked = FakeHands(edit()), []
        llm = FakeLLM(call("type_text", {"n": 1, "text": "hello Mom", "field": field, "submit": True, "effect": effect}))
        out = await op(llm, Screen(view(edit("Write"), process=process)), hands, asked=asked, answer=False).run()
        assert "stopped" in out and hands.log == []
        assert "hello Mom" in asked[0]                         # the user hears the real text
    assert all("hello Mom" not in what for _, what, _ in logged)   # and it is never logged


async def test_enter_after_a_draft_in_a_chat_app_needs_yes():
    hands, asked = FakeHands(edit()), []
    llm = FakeLLM(call("type_text", {"n": 1, "text": "hi", "field": "message", "effect": "none"}),
                  call("press_keys", {"keys": "enter", "effect": "none"}), finish("Sent."))
    await op(llm, Screen(view(edit("Write"), process="telegram.exe")), hands, asked=asked).run()
    assert len(asked) == 1 and "hi" in asked[0] and hands.log[-1] == ("press", "enter")


@pytest.mark.parametrize("field, text, asks", [
    ("other", "FFF6E5", False),                  # a colour in a design app
    ("other", "1080 px", False), ("other", "72%", False),
    ("document", "A whole line of the poster text", False),
    ("other", "see you at five then", True),     # anything else in an unknown field might be a message
    ("other", "ok", True), ("other", "cafe", True), ("other", "add", True), ("other", "decade", True),
    ("other", "#fff", False), ("message", "123", True)])
async def test_enter_after_a_value_is_not_a_send(field, text, asks):
    hands, asked = FakeHands(edit()), []
    llm = FakeLLM(call("type_text", {"n": 1, "text": text, "field": field, "effect": "none"}),
                  call("press_keys", {"keys": "enter", "effect": "none"}), finish())
    await op(llm, Screen(view(edit("#:"), title="Photopea - Google Chrome", process="chrome.exe")), hands, asked=asked).run()
    assert bool(asked) == asks and hands.log[-1] == ("press", "enter")


async def test_commit_buttons_need_yes_but_long_titles_do_not():
    send, video = Control(BUTTON, "Send", (100, 50, 140, 70)), \
        Control(50005, "How to delete a git branch the right way", (100, 90, 300, 110))
    asked: list = []
    llm = FakeLLM(call("click", {"n": 2, "effect": "none"}), call("click", {"n": 1, "effect": "none"}))
    hands = FakeHands()
    await op(llm, Screen(view(send, video)), hands, asked=asked, answer=False).run()
    assert hands.log == [("click", 200, 100)] and len(asked) == 1 and "Send" in asked[0]


@pytest.mark.parametrize("control,focus", [
    (edit("Anything", password=True), None), (edit("Card number"), None), (edit("x"), edit(password=True))])
async def test_passwords_are_never_typed(control, focus):
    hands = FakeHands(focus)
    llm = FakeLLM(call("type_text", {"n": 1, "text": "secret", "field": "other", "effect": "none"}), finish("x", ok=False))
    await op(llm, Screen(view(control)), hands).run()
    assert not [e for e in hands.log if e[0] == "type"]


async def test_windows_key_and_terminals_are_refused():
    hands = FakeHands(edit())
    llm = FakeLLM(call("press_keys", {"keys": "win+r", "effect": "none"}),
                  call("type_text", {"n": 1, "text": "del x", "field": "other", "effect": "none"}), finish("x", ok=False))
    await op(llm, Screen(view(edit("Terminal"), process="windowsterminal.exe")), hands).run()
    assert hands.log == []


async def test_picture_point_is_scaled_to_the_screen():
    hands = FakeHands()
    llm = FakeLLM(call("click", {"x": 10, "y": 20, "effect": "none"}), finish())
    await op(llm, Screen(view(scale=1.5)), hands).run()
    assert hands.log == [("click", 115, 80)]


async def test_gives_up_honestly_when_nothing_changes():
    llm = FakeLLM(*[call("click", {"n": 1, "effect": "none"}) for _ in range(20)])
    out = await op(llm, Screen(view(Control(BUTTON, "Dead", (100, 50, 140, 70)))), FakeHands()).run()
    assert "stuck" in out and len(llm.calls) == 5
    assert "NOTHING CHANGED" in llm.calls[2][1][-1]["content"][0]["text"]


async def test_open_app_then_continue_in_it():
    reg, opened = ToolRegistry(), []

    @tool("open_app", "Open", {"name": {"type": "string"}})
    def open_app(name: str) -> str:
        opened.append(name)
        return f"Opening {name}."
    reg.add(open_app)
    llm = FakeLLM(call("open_app", {"name": "Spotify"}), call("click", {"n": 1, "effect": "none"}), finish("Playing."))
    o = op(llm, Screen(view(title="Desktop"), view(Control(BUTTON, "Play", (100, 50, 140, 70)))), FakeHands())
    o.ctx["tools"] = reg
    assert await o.run() == "Playing." and opened == ["Spotify"] and o.did == ["opened Spotify", "clicked 'Play'"]


async def test_question_then_answer_continues_the_task():
    ctx = {"llm": FakeLLM(call("ask_user", {"question": "Which Dara, work or school?"})), "tools": ToolRegistry()}
    kw = {"hands": FakeHands(), "look": Screen(view()), "settle_fn": lambda: None}
    assert await operate(ctx, "open the chat with Dara", **kw) == "Which Dara, work or school?"
    ctx["llm"] = FakeLLM(finish("Opened."))
    assert await operate(ctx, "the work one", **kw) == "Opened."
    system = ctx["llm"].calls[0][1][0]["content"]
    assert "open the chat with Dara" in system and "Which Dara" in system


async def test_mouse_in_the_corner_stops_everything():
    class Taken(FakeHands):
        def click(self, *a, **k):
            raise Stop
    ctx = {"llm": FakeLLM(call("click", {"n": 1, "effect": "none"})), "tools": ToolRegistry()}
    out = await operate(ctx, "x", hands=Taken(), look=Screen(view(edit("a"))), settle_fn=lambda: None)
    assert "stopped" in out


async def test_plain_talk_is_not_taken_as_done():
    llm = FakeLLM(reply("I've searched for it!"), finish("Now it is."))
    assert await op(llm, Screen(view()), FakeHands()).run() == "Now it is."


async def test_follow_up_without_the_name(memory):
    """Shortly after talking, a sentence no word list knows is judged by the model; trouble means no."""
    import asyncio

    from owen.core.app import Owen
    o = Owen.__new__(Owen)
    o.memory, o.loop = memory, asyncio.get_running_loop()
    for said, want in (("YES", True), ("NO", False), ("", False)):
        o.llm = FakeLLM(reply(said))
        assert await asyncio.to_thread(o._meant_for_me, "seek Cambodia") is want
    o.llm = None
    assert await asyncio.to_thread(o._meant_for_me, "seek Cambodia") is False


async def test_cursor_must_be_in_the_numbered_field_too():
    """A numbered search box was clicked but the page kept the focus: click again, then refuse. Never Ctrl+A the page."""
    hands = FakeHands(Control(DOC, "YouTube", (0, 0, 9, 9), focused=True, readonly=True))
    llm = FakeLLM(call("type_text", {"n": 1, "text": "x", "field": "search", "submit": True, "effect": "none"}),
                  finish("no", ok=False))
    await op(llm, Screen(view(edit("Search"))), hands).run()
    assert [e[0] for e in hands.log] == ["click", "click"]


async def test_wrong_text_is_not_submitted():
    hands = FakeHands(edit("Search", value="something else"))
    llm = FakeLLM(call("type_text", {"n": 1, "text": "Jar of Love", "field": "search", "submit": True, "effect": "none"}),
                  finish("no", ok=False))
    await op(llm, Screen(view(edit("Search"))), hands).run()
    assert ("press", "enter") not in hands.log


async def test_does_not_reopen_the_site_it_is_already_on():
    llm = FakeLLM(call("open_website", {"site": "https://www.youtube.com"}), finish("ok"))
    o = op(llm, Screen(view(title="jar of love - YouTube")), FakeHands())
    reg = ToolRegistry()
    reg.add(tool("open_website", "x", {"site": {"type": "string"}})(lambda site: pytest.fail("opened again")))
    o.ctx["tools"] = reg
    await o.run()
    assert o.did == []


async def test_hover_drag_window_and_back():
    hands = FakeHands()
    slider = Control(50015, "Seek", (200, 60, 400, 80))
    llm = FakeLLM(call("hover", {"n": 1}), call("drag", {"n": 1, "to_x": 290, "to_y": 20, "effect": "none"}),
                  call("press_keys", {"keys": "alt+left", "effect": "none"}), call("window", {"action": "maximize"}), finish())
    o = op(llm, Screen(*[view(slider, title=str(i)) for i in range(6)]), hands)
    await o.run()
    assert hands.log == [("hover", 300, 70), ("drag", (300, 70), (390, 70)), ("press", "alt", "left"), ("window", "maximize")]
    assert o.did[-1] == "maximized the window"


async def test_drawing_shapes_and_free_hand():
    """A circle with shift held, then a smile through several points; a point off the picture is refused."""
    hands = FakeHands()
    llm = FakeLLM(call("drag", {"x": 10, "y": 10, "to_x": 50, "to_y": 50, "hold": "shift", "effect": "none"}),
                  call("draw", {"points": [[20, 40], [30, 45], [40, 40]], "effect": "none"}),
                  call("draw", {"points": [[20, 40], [9999, 45]], "effect": "none"}), finish())
    o = op(llm, Screen(*[view(title=str(i)) for i in range(6)]), hands)
    await o.run()
    drag, stroke = hands.log[0], hands.log[1]
    assert drag[0] == "drag" and drag[-1] == "shift"
    assert stroke[0] == "stroke" and len(stroke[1]) == 3 and stroke[2] == ""
    assert len(hands.log) == 2 and "drew a stroke through 3 points" in o.did


async def test_covered_controls_are_used_without_the_mouse():
    """A floating widget lies over the whole control: focus/invoke it directly, never click the widget."""
    hands = FakeHands(edit("Search", focused=True))
    hands.cover = "Island"
    llm = FakeLLM(call("type_text", {"n": 1, "text": "x", "field": "search", "submit": True, "effect": "none"}),
                  call("click", {"x": 5, "y": 5, "effect": "none"}), finish("no", ok=False))
    await op(llm, Screen(view(edit("Search", el=object())), view(edit("Search"), title="2")), hands).run()
    assert hands.log == [("focus", "Search"), ("type", "x", True), ("press", "enter")]
    assert "covered by 'Island'" in llm.calls[2][1][-2]["content"]


def test_clear_point_moves_beside_the_widget(monkeypatch):
    from owen.skills import _input
    monkeypatch.setattr(_input, "window_at", lambda x, y: 2 if 774 <= x <= 1194 and y <= 60 else 1)
    monkeypatch.setattr(_input, "pid_of", lambda h: h)
    monkeypatch.setattr(_input, "window_title", lambda h: "Island")
    box = (660, 34, 1206, 74)
    assert _input.clear_point(1, (500, 54), box) == ((500, 54), "")
    spot, name = _input.clear_point(1, (933, 54), box)
    assert name == "Island" and spot and _input.window_at(*spot) == 1
    assert _input.clear_point(1, (933, 30), (900, 20, 960, 50)) == (None, "Island")


async def test_enter_after_typing_a_file_name_needs_no_yes():
    async def run(process):
        asked, hands = [], FakeHands(edit("beta.txt", focused=True))

        async def no(summary):
            asked.append(summary)
            return False
        views = [view(edit("beta.txt", focused=True), title=str(i)) for i in range(5)]
        for v in views:
            v.process = process
        llm = FakeLLM(call("type_text", {"n": 1, "text": "report.txt", "field": "other", "effect": "none"}),
                      call("press_keys", {"keys": "enter", "effect": "none"}), finish(), finish())
        o = op(llm, Screen(*views), hands)
        o.ctx["confirm"] = no
        await o.run()
        return asked, ("press", "enter") in hands.log
    assert await run("explorer.exe") == ([], True)
    asked, pressed = await run("someapp.exe")          # unknown app: still asks
    assert len(asked) == 1 and not pressed


async def test_reads_whole_pages_and_goes_on_to_the_next(monkeypatch):
    from owen.skills import documents
    monkeypatch.setattr(documents, "LAST", {"title": "", "text": ""})
    texts = ["first page " * 2000, "second page"]
    n = [0]

    def read(hwnd):
        return texts[n[0]]

    class Next(FakeHands):
        def click(self, view, x, y, button="left", double=False):
            n[0] = 1
            return super().click(view, x, y, button, double)
    link = Control(50005, "Next page", (200, 60, 400, 80))
    llm = FakeLLM(call("read_page", {}), call("read_page", {"part": 2}), call("read_page", {"part": 2}),
                  call("click", {"n": 1, "effect": "none"}), call("read_page", {}), finish("It says this."))
    o = op(llm, Screen(view(link)), Next(), goal="read all pages")
    o.read = read
    assert await o.run() == "It says this."
    tool_results = [m["content"] for m in llm.calls[-1][1] if m["role"] == "tool"]
    assert "Part 1 of 2" in tool_results[0] and "Part 2 of 2" in tool_results[1]
    assert "already read" in tool_results[2] and "second page" in tool_results[4]
    assert documents.LAST["text"].endswith("second page") and "first page" in documents.LAST["text"]


def test_read_text_is_tidy_and_hides_secrets():
    from owen.skills._reader import tidy
    assert tidy("a\u00a0 b\r\n\r\n  c ") == "a b\nc"
    out = tidy("OPENROUTER_API_KEY=sk-123 and password: hunter2\nthe token ring network")
    assert "sk-123" not in out and "hunter2" not in out and "the token ring network" in out
