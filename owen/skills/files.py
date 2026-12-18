"""Files: read, write, make folders, copy, move and delete (to the recycle bin), directly and without clicking.

New things and moves are 🟡 (logged). Replacing or deleting something that exists is 🔴 (asks first).
Windows' own folders, programs and places that hold secrets are off limits."""
from __future__ import annotations

import ctypes
import html
import os
import re
import shutil
import time
import zipfile
from ctypes import wintypes
from pathlib import Path

from owen.core.safety import Safety
from owen.skills import _reader, documents
from owen.skills.base import Tool, tool

PART = 5500                                       # characters read per call
# The real places, also when OneDrive has moved them.
_KNOWN = {"desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
          "downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
          "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}", "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}"}
_PROGRAMS = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jse", ".wsf", ".msi", ".lnk", ".scr", ".reg", ".com", ".hta",
             ".url", ".dll", ".pif"}
_PRIVATE = re.compile(r"(^|[\\/])(\.env(\.[\w.]+)?|\.ssh|\.aws|\.gnupg|id_[a-z0-9]+|credentials[\w.]*|login data|"
                      r"[^\\/]*\.(pem|pfx|key|kdbx))([\\/]|$)", re.I)


def known_folder(name: str) -> Path | None:
    guid = _KNOWN.get(name.strip().lower().removeprefix("my "))
    if not guid:
        return None
    raw, out = (ctypes.c_byte * 16)(), ctypes.c_wchar_p()
    try:
        ctypes.windll.ole32.CLSIDFromString(guid, ctypes.byref(raw))
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(raw), 0, None, ctypes.byref(out)) == 0 and out.value:
            return Path(out.value)
    except (OSError, AttributeError):
        pass
    return Path.home() / name.strip().capitalize()


def resolve(path: str) -> Path:
    """'Desktop/notes.txt', '~/x' or a full path -> the real path. A bare name means Documents."""
    s = os.path.expandvars(path.strip().strip('"'))
    if not s:
        raise ValueError("no path given")
    p = Path(s).expanduser()
    if not p.is_absolute():
        base = known_folder(p.parts[0])
        p = base.joinpath(*p.parts[1:]) if base else known_folder("documents") / p
    p = Path(os.path.abspath(p))
    if _PRIVATE.search(str(p)):
        raise PermissionError("that place holds passwords or keys, so I leave it alone")
    return p


def _writable(path: str) -> Path:
    p = resolve(path)
    low = str(p).lower()
    off = [os.environ.get(v, "").lower() for v in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "APPDATA",
                                                   "LOCALAPPDATA")]
    if any(o and (low == o or low.startswith(o + "\\")) for o in off) or len(p.parts) < 2:
        raise PermissionError("that is a Windows or program folder, so I don't change it")
    return p


def free_name(p: Path) -> Path:
    """p, or 'name (2).ext' when p is taken: never write over something by accident."""
    n, q = 2, p
    while q.exists():
        q = p.with_name(f"{p.stem} ({n}){p.suffix}")
        n += 1
    return q


# ---------------------------------------------------------------- Word files, without extra packages
def _docx(text: str) -> bytes:
    """A simple, clean Word file: '# ' and '## ' lines become headings, '- ' lines bullets, '**x**' bold."""
    import io

    def run(t: str) -> str:
        out = []
        for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", t)):
            if part:
                out.append(f"<w:r>{'<w:rPr><w:b/></w:rPr>' if i % 2 else ''}<w:t xml:space=\"preserve\">{html.escape(part, False)}</w:t></w:r>")
        return "".join(out)
    body = []
    for line in text.replace("\r", "").split("\n"):
        m = re.match(r"(#{1,3})\s+(.*)", line)
        b = re.match(r"\s*[-*•]\s+(.*)", line)
        if m:
            body.append(f'<w:p><w:pPr><w:pStyle w:val="Heading{len(m.group(1))}"/></w:pPr>{run(m.group(2))}</w:p>')
        elif b:
            body.append(f'<w:p><w:pPr><w:ind w:left="500" w:hanging="250"/></w:pPr>{run("•  " + b.group(1))}</w:p>')
        else:
            body.append(f"<w:p>{run(line)}</w:p>")
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    font = '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Khmer OS Siemreap"/>'
    heads = "".join(f'<w:style w:type="paragraph" w:styleId="Heading{n}"><w:name w:val="heading {n}"/><w:pPr><w:spacing w:before="240" '
                    f'w:after="80"/></w:pPr><w:rPr>{font}<w:b/><w:sz w:val="{size}"/></w:rPr></w:style>' for n, size in ((1, 36), (2, 28), (3, 24)))
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    pkg, office = "http://schemas.openxmlformats.org/package/2006", "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    kind = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", f'{head}<Types xmlns="{pkg}/content-types"><Default Extension="rels" '
                   'ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   f'<Override PartName="/word/document.xml" ContentType="{kind}.document.main+xml"/>'
                   f'<Override PartName="/word/styles.xml" ContentType="{kind}.styles+xml"/></Types>')
        z.writestr("_rels/.rels", f'{head}<Relationships xmlns="{pkg}/relationships"><Relationship Id="r1" Type="{office}/officeDocument" '
                   'Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", f'{head}<Relationships xmlns="{pkg}/relationships"><Relationship Id="r1" '
                   f'Type="{office}/styles" Target="styles.xml"/></Relationships>')
        z.writestr("word/styles.xml", f'{head}<w:styles {ns}><w:docDefaults><w:rPrDefault><w:rPr>{font}<w:sz w:val="22"/></w:rPr></w:rPrDefault>'
                   f'<w:pPrDefault><w:pPr><w:spacing w:after="120"/></w:pPr></w:pPrDefault></w:docDefaults>{heads}</w:styles>')
        z.writestr("word/document.xml", f'{head}<w:document {ns}><w:body>{"".join(body)}<w:sectPr/></w:body></w:document>')
    return buf.getvalue()


_FORMULA = re.compile(r"=[A-Za-z0-9 ()+\-*/.,:;$<>=&%\"!']+$")
_REACHES_OUT = re.compile(r"webservice|hyperlink|call|exec|filterxml|dde|import|rtd", re.I)


def _xlsx(text: str) -> bytes:
    """An Excel file from comma-separated lines. '=SUM(B2:B5)' becomes a live formula; the first line is the bold header."""
    import csv
    import io

    def column(i: int) -> str:
        name = ""
        while i >= 0:
            name, i = chr(65 + i % 26) + name, i // 26 - 1
        return name
    rows = [r for r in csv.reader(io.StringIO(text.strip()), skipinitialspace=True)]
    widths: dict[int, int] = {}
    lines = []
    for y, row in enumerate(rows, 1):
        cells = []
        for x, raw in enumerate(row):
            v, at = raw.strip(), f'{column(x)}{y}'
            widths[x] = max(widths.get(x, 8), min(60, len(v) + 3))
            style = ' s="1"' if y == 1 else ""
            if re.fullmatch(r"-?\d+(\.\d+)?", v) and not re.match(r"-?0\d", v):
                cells.append(f'<c r="{at}"{style}><v>{v}</v></c>')
            elif _FORMULA.match(v) and not _REACHES_OUT.search(v):
                cells.append(f'<c r="{at}"{style}><f>{html.escape(v[1:], False)}</f></c>')
            elif v:
                cells.append(f'<c r="{at}" t="inlineStr"{style}><is><t xml:space="preserve">{html.escape(v, False)}</t></is></c>')
        lines.append(f'<row r="{y}">{"".join(cells)}</row>')
    cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in sorted(widths.items()))
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    pkg, office = "http://schemas.openxmlformats.org/package/2006", "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", f'{head}<Types xmlns="{pkg}/content-types"><Default Extension="rels" '
                   'ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   f'<Override PartName="/xl/workbook.xml" ContentType="{kind}.sheet.main+xml"/>'
                   f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{kind}.worksheet+xml"/>'
                   f'<Override PartName="/xl/styles.xml" ContentType="{kind}.styles+xml"/></Types>')
        z.writestr("_rels/.rels", f'{head}<Relationships xmlns="{pkg}/relationships"><Relationship Id="r1" Type="{office}/officeDocument" '
                   'Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/_rels/workbook.xml.rels", f'{head}<Relationships xmlns="{pkg}/relationships"><Relationship Id="r1" '
                   f'Type="{office}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="r2" Type="{office}/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", f'{head}<workbook xmlns="{main}" xmlns:r="{office}"><sheets><sheet name="Sheet1" sheetId="1" r:id="r1"/></sheets>'
                   '<calcPr fullCalcOnLoad="1"/></workbook>')
        z.writestr("xl/styles.xml", f'{head}<styleSheet xmlns="{main}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
                   '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
                   '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf fontId="0"/>'
                   '<xf fontId="1" applyFont="1"/></cellXfs></styleSheet>')
        z.writestr("xl/worksheets/sheet1.xml", f'{head}<worksheet xmlns="{main}"><cols>{cols}</cols><sheetData>{"".join(lines)}</sheetData></worksheet>')
    return buf.getvalue()


_made: dict[Path, int] = {}                       # files written by Owen himself, and when: those he may update


def _save(p: Path, content: str) -> str:
    if p.suffix.lower() in _PROGRAMS:
        return "Error: I don't write programs or scripts this way. For code, use the coding tools."
    if p.suffix.lower() in (".pptx", ".pdf", ".doc", ".xls"):
        return f"Error: I can't make {p.suffix} files directly. Use .docx for a document or .xlsx for a table."
    p.parent.mkdir(parents=True, exist_ok=True)
    data = _docx(content) if p.suffix.lower() == ".docx" else _xlsx(content) if p.suffix.lower() == ".xlsx" else content.encode("utf-8-sig" if p.suffix.lower() == ".csv" else "utf-8")
    p.write_bytes(data)
    _made[p] = p.stat().st_mtime_ns
    kind = {".xlsx": "a real Excel workbook; formulas work", ".docx": "a real Word document"}.get(p.suffix.lower(), "text")
    return f"Saved {p} ({kind}, {len(content.split())} words)."


# ---------------------------------------------------------------- the tools
def write_file(path: str, content: str, update: bool = False) -> str:
    p = _writable(path)
    p = p if p.suffix else p.with_suffix(".txt")
    if update and p.is_file():
        if _made.get(p) != p.stat().st_mtime_ns:      # the user's own, or changed by them since
            return f"Error: {p} is not a file I made, or it was changed since. Use replace_file, which asks first."
        return _save(p, content).replace("Saved", "Updated", 1)
    return _save(free_name(p), content)


def replace_file(path: str, content: str) -> str:
    p = _writable(path)
    return _save(p, content) if p.is_file() else f"Error: {p} doesn't exist."


def read_file(path: str, start: int = 0) -> str:
    _, text = documents.load(str(resolve(path)))
    text = _reader.tidy(text)
    part = text[int(start):int(start) + PART]
    more = int(start) + len(part)
    tail = f"\n[{len(text) - more} characters left: call again with start={more}]" if more < len(text) else "\n[end]"
    return f"<file name=\"{Path(path).name}\">\n{part}\n</file>{tail}" if part else "The file is empty."


def list_folder(path: str = "Desktop") -> str:
    p = resolve(path)
    if not p.is_dir():
        return f"Error: there is no folder {p}."
    items = sorted((i for i in p.iterdir() if not i.name.startswith(".")), key=lambda i: i.stat().st_mtime, reverse=True)
    lines = [f"{'[folder] ' if i.is_dir() else ''}{i.name}" + ("" if i.is_dir() else f" ({max(1, i.stat().st_size // 1024)} KB, "
             f"{time.strftime('%Y-%m-%d', time.localtime(i.stat().st_mtime))})") for i in items[:80]]
    return f"{p}, newest first, {len(items)} items:\n" + "\n".join(lines) if items else f"{p} is empty."


def make_folder(path: str) -> str:
    p = _writable(path)
    if p.is_dir():
        return f"{p} already exists."
    p.mkdir(parents=True)
    return f"Made the folder {p}."


def _transfer(source: str, to: str, copy: bool) -> str:
    src, dst = (resolve if copy else _writable)(source), _writable(to)
    if not src.exists():
        return f"Error: {src} doesn't exist."
    if dst.is_dir():
        dst = dst / src.name
    if src == dst:
        return "Error: that is where it already is."
    if dst.suffix.lower() in _PROGRAMS and dst.suffix.lower() != src.suffix.lower():
        return "Error: I don't turn files into programs."
    dst = free_name(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if copy:
        shutil.copytree(src, dst) if src.is_dir() else shutil.copy2(src, dst)
    else:
        shutil.move(str(src), str(dst))
    return f"{'Copied' if copy else 'Moved'} {src.name} to {dst}."


class _FileOp(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR)]


def delete_file(path: str) -> str:
    """To the recycle bin, never for good."""
    p = _writable(path)
    if not p.exists():
        return f"Error: {p} doesn't exist."
    if p in (Path.home(), *filter(None, (known_folder(k) for k in _KNOWN))):
        return "Error: I won't delete a whole main folder."
    op = _FileOp(None, 3, str(p) + "\0", None, 0x40 | 0x10 | 0x4 | 0x400)     # undo, no questions, no window
    if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) or p.exists():
        return f"Error: Windows wouldn't delete {p.name}. It may be open."
    return f"{p.name} is in the recycle bin."


def _name(a: dict, key: str = "path") -> str:
    return str(a.get(key) or "?")


def setup(context: dict) -> list[Tool]:
    s = {"type": "string"}

    def need(*must: str, **props: dict) -> dict:
        return {"type": "object", "properties": props, "required": list(must)}

    def guarded(fn):
        import asyncio

        async def run(**a):
            try:
                return await asyncio.to_thread(fn, **a)
            except (OSError, ValueError, shutil.Error) as e:
                return f"Error: {e}"
        return run
    where = "Path like Desktop/plan.docx, Documents/Trip/list.txt or a full path"
    return [
        tool("read_file", "Read the text of a file (Word, Excel, PowerPoint, PDF, text, csv, code). Long files come in parts.",
             need("path", path={**s, "description": where}, start={"type": "integer"}))(guarded(read_file)),
        tool("list_folder", "List what is in a folder, newest first.", need("path", path={**s, "description": where}))(guarded(list_folder)),
        tool("write_file", "Only when the owner asks for a file or document to be made or saved. (To write something IN an "
             "app - a note in Notepad, a message - type it there with computer_task and leave it unsaved.) "
             "Creates a new file with finished content: .docx (Word; # headings, - bullets, **bold**), .xlsx (Excel; comma-separated "
             "lines, formulas like =SUM(B2:B5)), .txt, .md, .csv, .html. Never overwrites: a taken name gets a number. To change "
             "a file you made yourself, give the same path, the whole new content and update=true. Returns the real path.",
             need("path", "content", path={**s, "description": where}, content={**s, "description": "The complete text"}, update={"type": "boolean"}), safety=Safety.NOTIFY,
             describe=lambda a: f"Writing {_name(a)}")(guarded(write_file)),
        tool("replace_file", "Replace the whole content of an existing file. Asks the user first.",
             need("path", "content", path=s, content=s), safety=Safety.CONFIRM, describe=lambda a: f"Replace what is in {_name(a)}.")(guarded(replace_file)),
        tool("make_folder", "Create a folder.", need("path", path={**s, "description": where}), safety=Safety.NOTIFY,
             describe=lambda a: f"Making the folder {_name(a)}")(guarded(make_folder)),
        tool("copy_file", "Copy a file or folder to a folder or new name.", need("source", "to", source=s, to=s), safety=Safety.NOTIFY,
             describe=lambda a: f"Copying {_name(a, 'source')} to {_name(a, 'to')}")(guarded(lambda source, to: _transfer(source, to, True))),
        tool("move_file", "Move or rename a file or folder.", need("source", "to", source=s, to=s), safety=Safety.NOTIFY,
             describe=lambda a: f"Moving {_name(a, 'source')} to {_name(a, 'to')}")(guarded(lambda source, to: _transfer(source, to, False))),
        tool("delete_file", "Move a file or folder to the recycle bin. Asks the user first.", need("path", path=s), safety=Safety.CONFIRM,
             describe=lambda a: f"Delete {_name(a)}, to the recycle bin.")(guarded(delete_file)),
    ]
