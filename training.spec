import sys

from PyInstaller.utils.hooks import collect_submodules, collect_data_files, collect_dynamic_libs, copy_metadata

WIN = sys.platform == "win32"
EPICS_LIBS = "win64" if WIN else "linux64"


def taurus_needed(item):
    src = item[0].replace("\\", "/")
    if "/icon/rrze-icons/" in src or "/icon/large/" in src or "/test/" in src:
        return False
    return WIN or "/icon/Tango/" not in src


def epics_needed(item):
    src = item[0].replace("\\", "/")
    return "/clibs/" not in src or f"/clibs/{EPICS_LIBS}/" in src


a = Analysis(
    ["main.py"],
    datas=[("ui/app.ico", "ui")] + [d for d in collect_data_files("taurus") if taurus_needed(d)]
          + copy_metadata("taurus") + copy_metadata("pint")
          + [d for d in collect_data_files("epics") if epics_needed(d)],
    binaries=[b for b in collect_dynamic_libs("epics") if epics_needed(b)],
    hiddenimports=["tango", "epics"] + collect_submodules("taurus.core") + collect_submodules("taurus.qt.qtgui.display"),
    excludes=["PyQt5.QtWebEngineWidgets", "PyQt5.QtWebEngineCore", "matplotlib", "scipy"],
)
if not WIN:
    a.binaries = [b for b in a.binaries if not b[1].startswith(("/usr/lib", "/lib"))]

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Training",
    icon="ui/app.ico",
    console=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Training")
