"""Designs made exactly: the smart model writes the whole design as an SVG, and Owen opens it in Photopea, where every
shape and every line of text is its own editable layer. Much better than clicking a design together on the screen."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Awaitable, Callable

from owen.core.config import DATA
from owen.core.safety import Safety
from owen.llm.client import text_of
from owen.skills.base import Tool, tool

log = logging.getLogger(__name__)
SVG_NS = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK)
PHOTOPEA = "https://www.photopea.com#"

PROMPT = """You are a senior graphic designer. Make the design the brief asks for as ONE complete SVG document. Reply with
the SVG only: no words before or after, no code fence.

First decide what it is
- A PICTURE (a drawing of a thing or a scene: "draw a lighthouse", "a cat", "a house by a lake"): a finished
  illustration with no text unless the brief asks for words. Plan it like an illustrator before writing: the subject large
  and centred, a background (sky, ground, water...) that fills the canvas, then the details the brief asks for. Build each
  object from clean shapes with real proportions (a tower tapers, a roof sits on its walls, windows line up), layered back
  to front. Colour: a harmonious palette of 4 to 7 colours with light and shade (a darker side, a highlight); simple
  line-art only if the brief asks for black and white. "More detail" means more parts that belong to THAT subject and
  its setting (a house: windows, a door, a chimney, a path; a cat: whiskers, fur markings, a collar; a city: lit
  windows, street lamps), never random marks.
- A DESIGN (poster, flyer, banner, logo, post, card, menu, mockup): follow the style the brief names faithfully: its
  typical colours, shapes, type, spacing and layout, as a designer who knows it well would. No style named? Choose one
  that suits the subject and say it in a comment at the top. Real, finished content: a strong headline, a short supporting
  line, and the details the brief gives. Use only facts from the brief; never invent an address, phone number, price, date
  or website. A small decorative graphic (drawn with shapes) is welcome. Clear hierarchy, aligned edges, generous margins,
  nothing touching the canvas edge by accident.

Technical rules (the file is opened in Photopea, every element becomes a layer)
- Root: <svg xmlns="http://www.w3.org/2000/svg" width=W height=H viewBox="0 0 W H">. Size from the brief; otherwise picture
  1200x900, poster 1080x1350, square post 1080x1080, story 1080x1920, banner 1500x500, flyer 1240x1754, logo 1000x1000.
- First element: a <rect> covering the whole canvas as the background.
- Only rect, circle, ellipse, line, polyline, polygon, path, text, tspan, g, linearGradient, radialGradient, stop.
  No filters, masks, clipPaths, patterns, images, scripts, CSS <style>, or external links.
- Shadows are drawn: put an offset copy of the shape (or text) underneath it in the shadow colour.
- Text stays real <text> (editable), one line per <text>, with x, y, font-family, font-size, fill and, for centred
  lines, text-anchor="middle". Fonts are Google Fonts by family name with font-weight for the weight, e.g. Archivo Black,
  Anton, Bebas Neue, Space Grotesk, Inter, Poppins, Montserrat, Rubik Mono One, Playfair Display, DM Serif Display,
  Caveat (Poppins with font-weight="800" is Poppins ExtraBold). Make sure every line fits: a heavy font's line is about
  0.7 x font-size per character wide, a normal one about 0.55.
- Give each <g> and important element an id that names it (headline, badge, cup, button).
- Keep the file compact, it must fit in one reply: at most about 150 elements and 15,000 characters. Whole-number
  coordinates, short paths (a few curve commands, not hundreds of points), repeated parts (waves, bricks, stars, grass)
  as a few shapes or one path each. Clean, bold shapes look better than many tiny ones.
"""

REVISE = """Here is the current design. Change it as asked, keep everything else as it is, and reply with the whole new SVG only.

Change: {change}

Current design:
{svg}"""

_ALLOWED = {"svg", "g", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text", "tspan", "defs",
            "linearGradient", "radialGradient", "stop", "title", "desc"}
_last: dict[str, Any] = {"svg": "", "brief": "", "path": None}


_TAG = re.compile(r"<(/?)([A-Za-z][\w:-]*)\b[^<>]*?(/?)>")


def finish_cut_svg(reply: str) -> str:
    """A reply that ran out of room mid-way (2026-12-19: twice at 9,000 tokens, 80 s each): keep every complete element
    and close what is still open. '' if there isn't enough to keep."""
    start = re.search(r"<svg\b", reply or "", re.I)
    if not start:
        return ""
    text, stack, end = reply[start.start():], [], 0
    for m in _TAG.finditer(text):
        closing, name, empty = m.group(1), m.group(2), m.group(3)
        if closing:
            if name not in stack:
                break
            while stack and stack.pop() != name:
                pass
        elif not empty:
            stack.append(name)
        end = m.end()
    if not stack or stack[0].lower() != "svg" or end < 200:
        return ""
    kept = text[:end]
    if stack[-1] in ("text", "tspan"):       # a half-written line of text: drop that element
        cut = kept.rfind(f"<{stack[-1]}")
        kept, stack = kept[:cut], stack[:-1]
    return kept + "".join(f"</{n}>" for n in reversed(stack))


def clean_svg(reply: str) -> str:
    """The SVG from a model reply, with nothing in it that could run or reach out. ValueError if there is none."""
    m = re.search(r"<svg\b.*</svg>", reply or "", re.S | re.I)
    text = m.group(0) if m else finish_cut_svg(reply)
    if not text:
        raise ValueError("no SVG in the reply")
    if not m:
        log.info("design: the reply was cut off; kept its complete part")
    if re.search(r"<!(DOCTYPE|ENTITY)", reply, re.I):
        raise ValueError("SVG with a DOCTYPE or ENTITY")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise ValueError(f"the SVG doesn't parse ({e})") from e
    for parent in list(root.iter()):
        for child in list(parent):
            if _local(child.tag) not in _ALLOWED:
                parent.remove(child)
    for el in root.iter():
        for k in list(el.attrib):
            v = el.attrib[k]
            outside = ("url(" in v and not re.fullmatch(r"\s*url\(#[\w-]+\)\s*", v)) or "javascript:" in v.lower()
            if _local(k).lower().startswith("on") or (_local(k) == "href" and not v.startswith("#")) or outside:
                del el.attrib[k]
    for el in root.iter():
        if _local(el.tag) in ("text", "tspan") and el.get("font-family"):
            el.set("font-family", font_name(el.get("font-family", ""), el.attrib.pop("font-weight", ""),
                                            el.get("font-style", "")))
    if not (root.get("width") and root.get("height")):
        vb = (root.get("viewBox") or "").split()
        if len(vb) != 4:
            raise ValueError("the SVG has no size")
        root.set("width", vb[2])
        root.set("height", vb[3])
    return ET.tostring(root, encoding="unicode")


_WEIGHTS = {"100": "Thin", "200": "ExtraLight", "300": "Light", "400": "Regular", "normal": "Regular", "500": "Medium",
            "600": "SemiBold", "700": "Bold", "bold": "Bold", "800": "ExtraBold", "900": "Black"}


def font_name(family: str, weight: str = "", style: str = "") -> str:
    """Photopea knows fonts by their full name: 'Archivo Black' -> 'ArchivoBlack-Regular', Poppins 700 -> 'Poppins-Bold'."""
    first = family.split(",")[0].strip().strip("'\"")
    if not first or "-" in first or first.lower() in ("sans-serif", "serif", "monospace"):
        return first or family
    heavy_name = re.search(r"\b(thin|light|medium|bold|black|heavy)\b", first, re.I)
    face = "Regular" if heavy_name else _WEIGHTS.get(str(weight).strip().lower(), "Regular")
    if style.strip().lower() == "italic":
        face = "Italic" if face == "Regular" else face + "Italic"
    return f"{first.replace(' ', '')}-{face}"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def summary(svg: str) -> str:
    """What is on it, for the model to tell the owner: size, the words, the named parts."""
    root = ET.fromstring(svg)
    words = [" ".join("".join(t.itertext()).split()) for t in root.iter() if _local(t.tag) == "text"]
    parts = [el.get("id") for el in root.iter() if el.get("id") and _local(el.tag) not in ("linearGradient", "radialGradient", "stop")]
    fill = next((el.get("fill") for el in root.iter() if _local(el.tag) == "rect"), "")
    return (f"{root.get('width')}x{root.get('height')}, background {fill}; text: "
            f"{'; '.join(w for w in words if w)[:300]}" + (f"; parts: {', '.join(parts[:15])}" if parts else ""))


def save(svg: str, brief: str) -> Path:
    """Kept in Owen's own data folder (not the owner's folders), so a later change starts from it."""
    folder = DATA / "designs"
    folder.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^a-z0-9]+", "-", brief.lower())[:40].strip("-") or "design"
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{name}.svg"
    path.write_text(svg, encoding="utf-8")
    return path


def photopea_url(svg: str) -> str:
    """Photopea opens files named in its address (its documented #{"files": [...]} setting); the design goes inline."""
    return PHOTOPEA + urllib.parse.quote(json.dumps({"files": [_data_uri(svg)]}))


def _data_uri(svg: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode()


async def _open_in_photopea(svg: str, replace: bool = False) -> str:
    """Photopea already open in Owen's browser: hand it the design (a new tab in front, the others untouched).
    Otherwise start Photopea with it. Photopea would bring back the documents of its last session on top of the new
    one; nothing of them is on screen any more, so that saved session is cleared first."""
    from owen.skills import browser
    b = browser._browser
    pages = [p for p in (b._ctx.pages if b._ctx is not None else []) if not p.is_closed() and "photopea.com" in p.url]
    for page in pages:
        try:
            if await page.evaluate("!!document.querySelector('canvas')"):   # the editor, not the welcome page
                if replace:                       # our own first try, a moment ago: it goes, the fixed one comes
                    await _run(page, "app.activeDocument.close(SaveOptions.DONOTSAVECHANGES);")
                await _run(page, f"app.open({json.dumps(_data_uri(svg))}, null, false);")
                await page.bring_to_front()
                _last["page"] = page
                return "Photopea (a new tab next to the earlier ones) in Owen's browser"
        except Exception:  # noqa: BLE001 - closed meanwhile: start fresh below
            continue
    page = await b.page()
    if not pages:
        try:
            cdp = await page.context.new_cdp_session(page)
            await cdp.send("Storage.clearDataForOrigin", {"origin": "https://www.photopea.com", "storageTypes": "indexeddb"})
        except Exception as e:  # noqa: BLE001
            log.info("design: couldn't clear Photopea's old session: %s", e)
    await page.goto(photopea_url(svg), wait_until="domcontentloaded")
    await page.bring_to_front()
    _last["page"] = page
    return "Photopea in Owen's browser"


async def _run(page: Any, script: str) -> None:
    """Photopea takes scripts (its Photoshop-like API) as messages to its window."""
    await page.evaluate("s => window.postMessage(s, '*')", script)
    await asyncio.sleep(0.5)


LOOK = """This is a design that was just opened in Photopea (the picture in the middle; ignore Photopea's own menus,
panels and ads). The brief was: {brief}

Check it like a strict art director. For a picture: is the subject clearly what was asked, large and well placed, with
believable proportions (parts that belong together touch and line up, nothing floating or cut in half), the details and
colours the brief asked for, and no stray shapes or marks? For a design: text cut off, overlapping or running off the
canvas; text hard to read on its background; a plain default font where a bold display font was clearly meant; shapes
misaligned or crowded; the style not looking like what the brief asked; something from the brief missing. Small taste
questions don't count.
Reply with OK alone if it is good. Otherwise reply with a short numbered list of concrete fixes (what, where, how)."""


async def _look_at_photopea(context: dict, brief: str) -> str:
    """'' when the design on screen is good, else the fixes the vision model asks for."""
    page = _last.get("page")
    if page is None or page.is_closed():
        return ""
    await asyncio.sleep(4)                        # fonts arrive a moment after the file
    shot = base64.b64encode(await page.screenshot(type="jpeg", quality=70)).decode()
    res = await context["llm"].chat("vision", [{"role": "user", "content": [
        {"type": "text", "text": LOOK.format(brief=brief)},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{shot}"}}]}], essential=False)
    verdict = text_of(res)
    return "" if re.match(r"\W*ok\b", verdict, re.I) or not verdict else verdict[:1200]


# ---------------------------------------------------------------- any app or website, not only Photopea
# Apps and sites that edit vector files get the SVG (every shape a layer); everything else gets a PNG picture.
VECTOR = re.compile(r"inkscape|illustrator|affinity|corel|krita|gimp|figma|canva|penpot|vectr|boxy|express|lunacy|"
                    r"sketch|photopea|draw\.io|excalidraw|libreoffice|word|powerpoint", re.I)
_qt_app: Any = None


def render_png(svg: str, path: Path, width: int = 0) -> Path:
    """The design as a PNG picture (for apps and sites that don't take SVG, and for checking it)."""
    from PySide6.QtCore import QByteArray
    from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    global _qt_app
    if QGuiApplication.instance() is None:        # typed mode has no window app; fonts need one
        _qt_app = QGuiApplication(["owen"])
    r = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    size = r.defaultSize()
    w = width or size.width()
    h = round(w * size.height() / max(1, size.width()))
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    r.render(p)
    p.end()
    img.save(str(path))
    return path


def _shell_open(program: Path, file: Path) -> None:
    """Open `file` with a program or its Start-menu shortcut, as 'Open with' would."""
    import ctypes
    ok = ctypes.windll.shell32.ShellExecuteW(None, "open", str(program), f'"{file}"', None, 1)
    if ok <= 32:
        raise OSError(f"couldn't start {program.name} ({ok})")


def hand_off(app: str, svg_path: Path, png_path: Path) -> tuple[str, str]:
    """Open the design in the app the owner named. Returns ('opened', app name), ('screen', what is left to do on the
    screen) or ('web', what to do on the website)."""
    from owen.skills import system
    f = svg_path if VECTOR.search(app) else png_path
    links = system.start_menu_shortcuts()
    if name := system.best_match(app, list(links)):
        _shell_open(links[name], f)
        return "opened", name
    aliases = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps"   # Store apps' own commands
    for exe in [*system.PROCESS_NAMES.get(app.lower().strip(), []), system.norm(app)]:
        if exe and (aliases / f"{exe}.exe").exists():
            _shell_open(aliases / f"{exe}.exe", f)
            return "opened", app
    apps = system.start_apps()
    if name := system.best_match(app, list(apps)):
        system.launch(f"shell:AppsFolder\\{apps[name]}")
        return "screen", (f"{name} is opening, but it can't be handed the file directly: open {f} in it with "
                          "computer_task (its Open or Import command, then type the path).")
    both = f"{svg_path} (vector, every shape a layer) and {png_path} (picture)"
    return "web", (f"{app} isn't installed here, so it is a website or web app: open it (open_website, in the owner's "
                   f"own browser if it needs their login), then upload the file with computer_task (its Upload, Import "
                   f"or Open button; type the path in the file box). Files: {both}.")


LOOK_FILE = """This is a design that was just made. The brief was: {brief}
""" + LOOK.split("\n", 2)[2]


async def _look_at_png(context: dict, brief: str, png: Path) -> str:
    """The same art-director check, on the picture itself (whatever app it goes to)."""
    shot = base64.b64encode(png.read_bytes()).decode()
    res = await context["llm"].chat("vision", [{"role": "user", "content": [
        {"type": "text", "text": LOOK_FILE.format(brief=brief)},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{shot}"}}]}], essential=False)
    verdict = text_of(res)
    return "" if re.match(r"\W*ok\b", verdict, re.I) or not verdict else verdict[:1200]


async def _make_for(context: dict, brief: str, change: str, app: str, did: str,
                    look: Callable[..., Awaitable[str]] | None, handoff: Callable[..., tuple[str, str]]) -> str:
    """Make it, check the picture, fix once - then open it once in the app (or say how to get it to the website)."""
    llm = context["llm"]
    svg, fixed, png = "", "", None
    for round_ in range(2):
        messages = [{"role": "system", "content": PROMPT}, {"role": "user", "content":
                    REVISE.format(change=change, svg=_last["svg"]) if change else f"Brief: {brief}"}]
        try:
            svg = await _write(llm, messages)
        except ValueError as e:
            if round_:
                break
            return f"I couldn't make the design ({e})."
        path = save(svg, brief)
        png = render_png(svg, path.with_suffix(".png"))      # quick; here, so typed mode makes its Qt app in its own thread
        _last.update(svg=svg, brief=brief, path=path)
        problems = await (look or _look_at_png)(context, brief, png) if round_ == 0 else ""
        if not problems:
            break
        log.info("design: fixing what the check found: %s", problems[:200])
        change, fixed = f"An art director checked it and asks for these fixes:\n{problems}", problems
    path = _last["path"]
    try:
        kind, what = await asyncio.to_thread(handoff, app, path, png)
    except Exception as e:  # noqa: BLE001
        log.warning("design: couldn't open it in %s: %s", app, e)
        kind, what = "screen", f"It didn't open in {app} ({type(e).__name__}): open {path} or {png} in it with computer_task."
    checked = f" I checked it and fixed: {fixed[:300]}." if fixed else " I checked it."
    head = f"{did} the design ({summary(svg)}).{checked} Files: {path} and {png} (Owen's data folder)."
    if kind == "opened":
        return f"{head} It is open in {what}. For more changes call make_design with `change` (and the same open_in)."
    return f"{head} Not open yet: {what}"


async def make_design(context: dict, brief: str, change: str = "",
                      opener: Callable[..., Awaitable[str]] | None = None,
                      look: Callable[..., Awaitable[str]] | None = None, open_in: str = "",
                      handoff: Callable[..., tuple[str, str]] | None = None) -> str:
    llm = context.get("llm")
    if llm is None:
        return "I can't design without a model."
    brief = " ".join((brief or "").split())
    if change and not _last["svg"]:
        change, brief = "", brief or change       # nothing to change yet: make it new
    if not brief and not change:
        return "What should I design?"
    if change:
        brief = _last["brief"]
    did = "Changed" if change else "Made"
    app = " ".join((open_in or "").split())
    if app and "photopea" not in app.lower():
        return await _make_for(context, brief, change, app, did, look, handoff or hand_off)
    open_it = opener or _open_in_photopea
    look = look or (_look_at_photopea if opener is None else None)
    svg, fixed = "", ""
    for round_ in range(2):                       # make it (or the change), look, and fix once what looks wrong
        if change:
            messages = [{"role": "system", "content": PROMPT},
                        {"role": "user", "content": REVISE.format(change=change, svg=_last["svg"])}]
        else:
            messages = [{"role": "system", "content": PROMPT}, {"role": "user", "content": f"Brief: {brief}"}]
        try:
            svg = await _write(llm, messages)
        except ValueError as e:
            if round_:                            # the first version is on screen already
                break
            return f"I couldn't make the design ({e})."
        path = save(svg, brief)
        _last.update(svg=svg, brief=brief, path=path)
        try:
            where = await open_it(svg, replace=bool(round_))
        except Exception as e:  # noqa: BLE001
            log.warning("design: couldn't open it: %s", e)
            return f"I made the design but couldn't open it ({type(e).__name__}). It is kept as {path}."
        problems = await look(context, brief) if look and round_ == 0 else ""
        if not problems:
            break
        log.info("design: fixing what the check found: %s", problems[:200])
        change, fixed = f"An art director checked it on screen and asks for these fixes:\n{problems}", problems
    checked = (f" I checked it on screen and fixed: {fixed[:300]}." if fixed else
               " I checked it on screen." if look else " Look at the screen to check it.")
    return (f"{did} the design and opened it in {where}; every shape and line of text is its own editable layer. "
            f"{summary(svg)}.{checked} For more changes call make_design with `change`. "
            f"(A copy is kept in Owen's data folder for changes; nothing was saved to the owner's folders.)")


async def _write(llm: Any, messages: list[dict]) -> str:
    """The SVG from the design model; asks once more if the reply isn't usable. ValueError when it never is."""
    why = ""
    for _ in range(2):
        res = await llm.chat("design", messages, essential=False)
        try:
            return clean_svg(text_of(res))
        except ValueError as e:
            why = str(e)
            log.info("design: %s; asking again", why)
            long_ = len(text_of(res)) > 20000
            ask = ("That was too long and got cut off. Make it simpler: fewer, bolder shapes, under 15,000 characters. "
                   "Reply with the complete SVG only.") if long_ else \
                f"That was not usable ({why}). Reply with the complete SVG only."
            messages = messages + [{"role": "assistant", "content": text_of(res)[:2000]},
                                   {"role": "user", "content": ask}]
    raise ValueError(why)


def setup(context: dict) -> list[Tool]:
    async def design_t(brief: str = "", change: str = "", open_in: str = "") -> str:
        return await make_design(context, brief, change, open_in=open_in)

    return [tool("make_design",
                 "Draw or design anything visual - a drawing or picture of anything (an animal, a place, a scene), an "
                 "illustration, poster, flyer, banner, logo, social post, card, menu, UI mockup - in any style. The whole "
                 "picture is made at once and checked, never stroke by stroke, then opened where the owner wants it: "
                 "Photopea as editable layers by default, or any app or website they name (open_in: Paint, Krita, "
                 "Inkscape, Illustrator, Canva, Figma...). Give the whole brief: what it shows, details, style, colours, "
                 "size. To adjust the last one, give only `change` (e.g. 'add colour', 'more detail', 'bigger title').",
                 {"brief": {"type": "string", "description": "What to design, with every detail the owner gave"},
                  "change": {"type": "string", "description": "Only for fixing the last design: what to change"},
                  "open_in": {"type": "string", "description": "The app or website the owner named for it; empty = Photopea"}},
                 safety=Safety.NOTIFY,
                 describe=lambda a: f"Design: {(a.get('change') or a.get('brief') or '')[:60]}")(design_t)]
