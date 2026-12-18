"""make_design: the smart model writes an SVG, it is cleaned, kept and opened in Photopea as layers."""
import base64
import json
import urllib.parse

import pytest

from owen.skills import design
from tests.conftest import FakeLLM, reply

POSTER = """Here you go:
```svg
<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1350" viewBox="0 0 1080 1350" onload="alert(1)">
  <rect width="1080" height="1350" fill="#FFF6E5"/>
  <script>alert(1)</script>
  <g id="headline"><rect x="88" y="128" width="900" height="300" fill="#000"/>
  <text x="540" y="300" font-family="Archivo Black" font-size="120" text-anchor="middle">OWEN COFFEE</text></g>
  <image href="https://evil.example/x.png"/>
  <a href="javascript:alert(1)"><text>bad</text></a>
  <rect id="badge" fill="url(https://evil.example/f)" style="x"/>
</svg>
```"""


def test_the_svg_is_cleaned() -> None:
    svg = design.clean_svg(POSTER)
    assert "script" not in svg and "onload" not in svg and "evil" not in svg and "javascript" not in svg
    assert "<image" not in svg and "OWEN COFFEE" in svg and 'id="headline"' in svg


@pytest.mark.parametrize("bad", ["no svg here", "<svg><rect></svg>",
                                 '<!DOCTYPE svg [<!ENTITY x "y">]><svg xmlns="http://www.w3.org/2000/svg" width="1" height="1">&x;</svg>',
                                 '<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>'])
def test_unusable_replies_are_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        design.clean_svg(bad)


def test_photopea_gets_the_design_in_its_address() -> None:
    url = design.photopea_url('<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>')
    files = json.loads(urllib.parse.unquote(url.split("#", 1)[1]))["files"]
    assert url.startswith("https://www.photopea.com#") and base64.b64decode(files[0].split(",", 1)[1]).startswith(b"<svg")


async def test_make_then_change(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(design, "DATA", tmp_path)
    monkeypatch.setitem(design._last, "svg", "")
    opened: list[str] = []

    async def opener(svg: str, replace: bool = False) -> str:
        opened.append((svg, replace))
        return "Photopea"
    bigger = POSTER.replace('font-size="120"', 'font-size="160"')
    llm = FakeLLM(reply("Sorry, here is a description instead."), reply(POSTER), reply(bigger))
    ctx = {"llm": llm}
    out = await design.make_design(ctx, "neobrutalism poster for Owen Coffee", opener=opener)
    assert out.startswith("Made the design") and "OWEN COFFEE" in out and "1080x1350" in out
    assert llm.calls[0][0] == "design" and len(opened) == 1 and len(list((tmp_path / "designs").iterdir())) == 1
    out = await design.make_design(ctx, "", change="bigger title", opener=opener)
    assert out.startswith("Changed") and 'font-size="160"' in opened[1][0]
    assert "bigger title" in llm.calls[-1][1][-1]["content"] and 'font-size="120"' in llm.calls[-1][1][-1]["content"]


async def test_it_looks_at_the_result_and_fixes_it_once(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(design, "DATA", tmp_path)
    monkeypatch.setitem(design._last, "svg", "")
    opened: list = []
    looks: list = []

    async def opener(svg: str, replace: bool = False) -> str:
        opened.append(replace)
        return "Photopea"

    async def look(ctx: dict, brief: str) -> str:
        looks.append(brief)
        return "1. The headline runs off the right edge: make it 96px."
    fixed = POSTER.replace('font-size="120"', 'font-size="96"')
    llm = FakeLLM(reply(POSTER), reply(fixed))
    out = await design.make_design({"llm": llm}, "poster", opener=opener, look=look)
    assert opened == [False, True] and len(looks) == 1            # the fixed one replaces the first try; one look only
    assert "runs off the right edge" in llm.calls[1][1][-1]["content"] and "fixed: 1. The headline" in out


@pytest.mark.parametrize("family, weight, style, name", [
    ("Archivo Black", "", "", "ArchivoBlack-Regular"), ("Archivo Black", "900", "", "ArchivoBlack-Regular"),
    ("'Poppins', sans-serif", "800", "", "Poppins-ExtraBold"), ("Anton", "", "", "Anton-Regular"),
    ("Inter", "bold", "italic", "Inter-BoldItalic"), ("Anton-Regular", "", "", "Anton-Regular"), ("serif", "", "", "serif")])
def test_font_names_photopea_knows(family, weight, style, name) -> None:
    assert design.font_name(family, weight, style) == name
    svg = design.clean_svg(f'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"><text font-family="{family}" '
                           f'font-weight="{weight or 400}">x</text></svg>')
    assert "font-weight" not in svg


def test_the_design_route_borrows_the_smart_model() -> None:
    from owen.llm.client import LLMClient
    c = LLMClient({"routes": {"fast": "f", "smart": "s"}, "fallback": []})
    assert c.chain("design") == ["s"] and c.chain("task") == ["f"]
