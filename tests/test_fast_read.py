"""Fast screen reading: one bulk (cached, pre-filtered) UIA call, slow path as fallback."""
from __future__ import annotations

from owen.skills import _input, screen, ui


class El:
    def __init__(self, name: str, kind: str = "button") -> None:
        self.CachedName = name
        self.CachedLocalizedControlType = kind
        self.CurrentName = name
        self.CurrentIsOffscreen = False

    @property
    def CurrentLocalizedControlType(self):  # must not be asked: the cache has it
        raise AssertionError("live call on the fast path")


class Found:
    def __init__(self, els) -> None:
        self.els = els
        self.Length = len(els)

    def GetElement(self, i):
        return self.els[i]


class Root:
    def __init__(self, els, cache_ok: bool = True) -> None:
        self.els, self.cache_ok, self.calls = els, cache_ok, []

    def FindAllBuildCache(self, scope, cond, req):
        self.calls.append(("cached", cond, tuple(req.props)))
        if not self.cache_ok:
            raise OSError("no caching here")
        return Found(self.els)

    def FindAll(self, scope, cond):
        self.calls.append(("slow",))
        return Found(self.els)


class Req:
    def __init__(self) -> None:
        self.props: list[int] = []

    def AddProperty(self, pid):
        self.props.append(pid)


class Auto:
    def __init__(self, root) -> None:
        self.root = root

    def ElementFromHandle(self, h):
        return self.root

    def CreateCacheRequest(self):
        return Req()

    def CreatePropertyCondition(self, pid, value):
        return ("is", pid, value)

    def CreateNotCondition(self, c):
        return ("not", c)

    def CreateAndCondition(self, a, b):
        return ("and", a, b)

    def CreateTrueCondition(self):
        return True


def _setup(monkeypatch, root):
    monkeypatch.setattr(screen, "_uia", lambda: (Auto(root), None))
    monkeypatch.setattr(_input, "target_window", lambda: 7)


def test_fast_path_filters_in_the_app_and_uses_the_cache(monkeypatch):
    root = Root([El("Play"), El(""), El("Search", "edit")])
    _setup(monkeypatch, root)
    names = [n for n, _ in screen.visible_elements()]
    assert names == ["Play", "Search"]
    kind, cond, props = root.calls[0]
    assert kind == "cached" and ("is", 30022, False) in cond[1:] and 30005 in props
    out = ui.snapshot()                    # kinds come from the cache, no live calls
    assert "2. Search (edit)" in out


def test_falls_back_to_slow_path(monkeypatch):
    root = Root([El("Play")], cache_ok=False)
    _setup(monkeypatch, root)
    assert [n for n, _ in screen.visible_elements()] == ["Play"]
    assert root.calls[-1] == ("slow",)


def test_prop_uses_live_value_when_not_cached():
    class Live:
        CurrentControlType = 50000
    assert screen.prop(Live(), "ControlType") == 50000
