"""File tools: real files in a temp folder; nothing is overwritten, secrets and system places stay closed."""
from pathlib import Path

import pytest

from owen.core.safety import Safety
from owen.skills import documents, files, system


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "known_folder", lambda name: tmp_path / name.lower() if name.lower() in files._KNOWN else None)
    for v in ("APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(v, str(tmp_path / "appdata"))
    return tmp_path


def test_word_file_round_trip(home: Path) -> None:
    said = files.write_file("Desktop/Trip plan.docx", "# Trip\nWe go to **Kampot** & Kep.\n- boots\n- water")
    path = home / "desktop" / "Trip plan.docx"
    assert str(path) in said and path.is_file()
    text = documents.docx_text(path)
    assert "Trip" in text and "Kampot & Kep." in text and "boots" in text and "**" not in text


def test_never_overwrites(home: Path) -> None:
    files.write_file("Documents/a.txt", "first")
    files.write_file("Documents/a.txt", "second")
    assert (home / "documents" / "a.txt").read_text("utf-8") == "first"
    assert (home / "documents" / "a (2).txt").read_text("utf-8") == "second"


def test_move_copy_and_list(home: Path) -> None:
    files.write_file("Desktop/a.txt", "x")
    files.make_folder("Desktop/Work")
    files._transfer("Desktop/a.txt", "Desktop/Work", True)
    files._transfer("Desktop/a.txt", "Desktop/b.txt", False)
    assert (home / "desktop/Work/a.txt").is_file() and (home / "desktop/b.txt").is_file() and not (home / "desktop/a.txt").exists()
    assert "[folder] Work" in files.list_folder("Desktop")


@pytest.mark.parametrize("path", ["C:/Windows/x.txt", "Documents/.env", "Documents/.ssh/config", "Desktop/id_rsa"])
def test_closed_places(path: str) -> None:
    with pytest.raises(PermissionError):
        files.write_file(path, "x")


def test_no_programs(home: Path) -> None:
    assert files.write_file("Desktop/run.bat", "del *").startswith("Error")
    files.write_file("Desktop/a.txt", "x")
    assert files._transfer("Desktop/a.txt", "Desktop/a.ps1", False).startswith("Error")


def test_long_files_come_in_parts(home: Path) -> None:
    files.write_file("Documents/long.txt", "word " * 3000)
    first = files.read_file("Documents/long.txt")
    assert f"start={files.PART}" in first
    assert "[end]" in files.read_file("Documents/long.txt", files.PART * 2)


def test_changing_and_deleting_ask_first() -> None:
    levels = {t.name: t.safety for t in files.setup({})}
    assert levels["replace_file"] == levels["delete_file"] == Safety.CONFIRM
    assert levels["write_file"] == levels["move_file"] == Safety.NOTIFY


def test_is_the_app_there(monkeypatch) -> None:
    monkeypatch.setattr(system, "start_menu_shortcuts", lambda: {"Telegram Desktop": Path("t.lnk"), "Google Password Manager": Path("p.lnk")})
    monkeypatch.setattr(system, "start_apps", lambda: {})
    monkeypatch.setattr(system, "registered_app", lambda n: None)
    assert system.find_app("Word").startswith("No")           # not the Pass-word manager
    assert system.find_app("telegram").startswith("Yes") and system.find_app("Photoshop").startswith("No")
    assert system.apps_named_in("open telegram and write to Dana") == ["Telegram Desktop"]
    assert "can't find an app called Photoshop" in system.open_app("Photoshop")      # no blind typing into Start


def test_a_shared_maker_name_is_not_a_match() -> None:
    names = ["Microsoft To Do", "Word", "Spotify", "Microsoft Teams"]
    assert system.best_match("Microsoft Word", names) == "Word"
    assert system.best_match("Microsoft Paint", ["Microsoft To Do", "Microsoft Teams"]) is None
    assert system.best_match("spotfy", names) == "Spotify" and system.best_match("teams", names) == "Microsoft Teams"


@pytest.mark.parametrize("title", ["id_rsa - Notepad", "server.pem - Visual Studio Code"])
def test_a_file_with_keys_is_never_photographed(monkeypatch, title: str) -> None:
    from owen.skills import _operator as op
    monkeypatch.setattr(op._input, "target_window", lambda: 5)
    monkeypatch.setattr(op._input, "focus_window", lambda h: None)
    monkeypatch.setattr(op._input, "process_name", lambda h: "editor.exe")
    monkeypatch.setattr(op._input, "window_title", lambda h: title)
    monkeypatch.setattr(op, "_picture", lambda v: pytest.fail("took a picture"))
    monkeypatch.setattr(op, "read_controls", lambda h, r: pytest.fail("read the text"))
    assert op.observe().image == ""


def test_excel_file_with_a_live_total(home: Path) -> None:
    import zipfile
    files.write_file("Desktop/budget.xlsx", 'Item,Amount\nRent,200\n"Food, drinks",150.5\nTotal,=SUM(B2:B3)\nBad,=WEBSERVICE("http://x")')
    with zipfile.ZipFile(home / "desktop" / "budget.xlsx") as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
    assert "<f>SUM(B2:B3)</f>" in sheet and "<v>150.5</v>" in sheet and "Food, drinks" in sheet
    assert "<f>WEBSERVICE" not in sheet           # a formula that reaches the internet stays plain text


def test_updates_only_its_own_files(home: Path) -> None:
    files.write_file("Desktop/b.xlsx", "Item,Amount\nRent,200\nTotal,=SUM(B2:B2)")
    assert files.write_file("Desktop/b.xlsx", "Item,Amount\nRent,200\nInternet,20\nTotal,=SUM(B2:B3)", update=True).startswith("Updated")
    text = files.read_file("Desktop/b.xlsx")      # and it can read it back, formula included
    assert "Internet, 20" in text and "[=SUM(B2:B3)]" in text and not (home / "desktop" / "b (2).xlsx").exists()
    mine = home / "desktop" / "mine.txt"
    mine.write_text("the user's", "utf-8")
    assert files.write_file("Desktop/mine.txt", "x", update=True).startswith("Error") and mine.read_text("utf-8") == "the user's"
