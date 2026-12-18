"""Keys and tokens on the screen never reach a model; menus and popups are not apps."""
from __future__ import annotations

from owen.core.safety import has_key, hide_keys
from owen.skills import _operator as O
from owen.skills._reader import tidy

KEY = "sk-or-v1-" + "a1b2c3d4e5" * 6        # made up, shaped like a real one


def test_key_shapes():
    for secret in (KEY, "ghp_" + "A1b2" * 9, "AKIA" + "ABCDEFGH12345678", "xoxb-1234567890-abcdef",
                   "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc123def456",
                   "-----BEGIN OPENSSH PRIVATE KEY-----", "Q7xK2mP9vL4nR8tY1wZ5cB3dF6gH0jS2aE4u"):
        assert has_key(f"tab: {secret} more"), secret
    for fine in ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "test_planner.py - myjarvis - Visual Studio Code",
                 "deskdive-openrouter.toml", "15% of 2340 = 351", "C:\\Users\\me\\Documents\\a_very_long_folder_name_here",
                 "3f786850e387550fdab836ed7e6dc881de23001b", "the quick brown fox jumps over the lazy dog again"):
        assert not has_key(fine), fine
    assert hide_keys(f"key = {KEY} ok") == "key = [hidden key] ok"


def test_read_text_hides_keys():
    assert KEY not in tidy(f"OPENROUTER {KEY}\nnext line") and "[hidden key]" in tidy(f"x {KEY}")


def test_the_operator_never_sends_a_key():
    v = O.View(1, f"{KEY[:30]} - Notepad", "notepad.exe", (0, 0, 800, 600))
    v.controls = [O.Control(50019, f"{KEY}. Modified.", (10, 10, 120, 30)),
                  O.Control(50004, "Text editor", (0, 40, 800, 600), value=f"token: {KEY}"),
                  O.Control(50019, "notes.txt. Unmodified.", (130, 10, 240, 30))]
    O._hide_keys(v)
    text = v.describe() + v.title
    assert KEY[:20] not in text and "[hidden key]" in text
    assert [c.secret for c in v.controls] == [True, True, False]


def test_popups_are_not_apps(monkeypatch):
    import ctypes
    from owen.skills import _apps

    from types import SimpleNamespace as N
    style = {1: 0x40000, 2: 0, 3: 0x80, 4: 0}              # app-window flag / nothing / tool window / nothing
    owner = {1: 9, 2: 9, 3: 0, 4: 0}                        # 1 and 2 belong to another window
    u = N(GetWindowLongW=lambda h, i: style[int(h.value)], GetWindow=lambda h, k: owner[int(h.value)])
    monkeypatch.setattr(ctypes, "windll", N(user32=u), raising=False)
    assert [_apps._tool_window(h) for h in (1, 2, 3, 4)] == [False, True, True, False]
