# PyInstaller spec for the Windows app. Build with packaging\build-installer.bat
# (or the "Windows installer" GitHub Actions workflow), not by hand.
# One-folder build: starts faster than one-file and keeps Qt's browser engine
# (used to turn Uber emails into PDFs) working.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent

datas = [(str(ROOT / "igloo_app" / "assets"), "igloo_app/assets")]
# Playwright's driver (Node.js + scripts) drives the installed Microsoft Edge for
# the Participants and Search Perk steps. No browser is bundled.
datas += collect_data_files("playwright")
datas += collect_data_files("segno")

hiddenimports = collect_submodules("igloo_app") + collect_submodules("igloo_perk")
hiddenimports += ["keyring.backends.Windows", "win32timezone"]

a = Analysis(
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "tests", "PySide6.Qt3DCore", "PySide6.QtQuick3D", "PySide6.QtCharts",
              "PySide6.QtDataVisualization", "PySide6.QtMultimedia", "PySide6.QtBluetooth"],
    noarchive=False,
)


def _keep(dest: str) -> bool:
    """Drop Qt files the app never uses: QML modules and non-English translations (~100 MB)."""
    d = dest.replace("\\", "/")
    if not d.startswith("PySide6/"):   # Windows wheels: PySide6/qml, PySide6/translations; Linux: PySide6/Qt/...
        return True
    if "/qml/" in d:
        return False
    if "/translations/" in d:
        name = d.rsplit("/", 1)[-1]
        return name in ("en-US.pak",) or name.endswith("_en.qm")
    return True


a.datas = [x for x in a.datas if _keep(x[0])]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="IglooExpenseManager",
    icon=str(ROOT / "packaging" / "build" / "app.ico"),
    console=False,
    version=str(ROOT / "packaging" / "build" / "file-version.txt"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="IglooExpenseManager")
