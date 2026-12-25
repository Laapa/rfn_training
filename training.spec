# Сборка:  pyinstaller training.spec   ->  dist/Training/Training(.exe)
# Сборка получается под ту систему, на которой собирали: Windows - build_exe.bat, Linux - build_linux.sh
import sys

from PyInstaller.utils.hooks import collect_submodules, collect_data_files, collect_dynamic_libs, copy_metadata

WIN = sys.platform == "win32"
EPICS_LIBS = "win64" if WIN else "linux64"      # библиотека CA - только для этой системы (pyepics везёт все)


def taurus_needed(item):
    """Из файлов Taurus берём нужное: темы иконок для его «больших» приложений (~85 МБ) нам не нужны -
    TaurusLed берёт картинки ламп из icon/extra-icons. Тема Tango нужна Taurus только на Windows."""
    src = item[0].replace("\\", "/")
    if "/icon/rrze-icons/" in src or "/icon/large/" in src or "/test/" in src:
        return False
    return WIN or "/icon/Tango/" not in src


def epics_needed(item):
    """Из clibs pyepics - только папка нашей системы."""
    src = item[0].replace("\\", "/")
    return "/clibs/" not in src or f"/clibs/{EPICS_LIBS}/" in src


a = Analysis(
    ["main.py"],
    # иконка окна + файлы и «паспорт» Taurus (он ищет свои модули по нему)
    datas=[("ui/app.ico", "ui")] + [d for d in collect_data_files("taurus") if taurus_needed(d)]
          + copy_metadata("taurus") + copy_metadata("pint")
          + [d for d in collect_data_files("epics") if epics_needed(d)],   # EPICS: caRepeater, README
    # .dll/.so библиотеки CA (ca, Com) - иначе PyInstaller их пропускает
    binaries=[b for b in collect_dynamic_libs("epics") if epics_needed(b)],
    # PyTango и Taurus подгружаются по ходу работы - перечисляем явно
    hiddenimports=["tango", "epics"] + collect_submodules("taurus.core") + collect_submodules("taurus.qt.qtgui.display"),
    excludes=["PyQt5.QtWebEngineWidgets", "PyQt5.QtWebEngineCore", "matplotlib", "scipy"],
)
if not WIN:
    # Linux: системные библиотеки той машины, где собирали (X11, xcb, fontconfig, dbus, libstdc++...), НЕ кладём -
    # они есть на любом Linux с рабочим столом, а копии с новой системы требуют новый glibc и не дали бы
    # запустить программу на системе постарше. Всё из пакетов Python (Qt, PyTango, numpy, EPICS) - кладём.
    # Исключение - сам Python: у системного (apt) libpython и модули (_ctypes и др.) тоже лежат в /usr/lib,
    # без них программа не запустится.
    def is_python(b):
        return b[2] == "EXTENSION" or b[0].split("/")[-1].startswith("libpython")
    a.binaries = [b for b in a.binaries if is_python(b) or not b[1].startswith(("/usr/lib", "/lib"))]

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Training",
    icon="ui/app.ico",                     # иконка exe
    console=False,                         # без чёрного окна консоли
)
coll = COLLECT(exe, a.binaries, a.datas, name="Training")
