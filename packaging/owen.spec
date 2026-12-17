# PyInstaller spec for Owen. Build from the project root:
#   .venv\Scripts\pyinstaller packaging\owen.spec --noconfirm
# Output: dist\Owen\Owen.exe (one-folder build; Inno Setup packs it into setup.exe).
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = SPECPATH + "\\.."

hidden = (
    collect_submodules("owen")          # skills are auto-discovered with pkgutil
    + collect_submodules("pycaw")
    + collect_submodules("comtypes")
    + collect_submodules("winrt")
    + ["pyttsx3.drivers", "pyttsx3.drivers.sapi5"]
)
datas = (
    collect_data_files("openwakeword")  # bundled melspec/embedding models
    + collect_data_files("faster_whisper")
)

a = Analysis(
    [ROOT + "\\main.py"],
    pathex=[ROOT],
    hiddenimports=hidden,
    datas=datas,
    excludes=["pytest", "tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Owen",
    console=False,          # tray app, no console window
    icon=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Owen")
