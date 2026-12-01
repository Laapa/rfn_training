import faulthandler
import os
import sys
import traceback
from datetime import datetime

from PyQt5 import QtWidgets, QtCore, QtGui

from gui import style
from gui.main_window import MainWindow
from trainer import config as cfg


def make_resonators(config, read_only=False):
    if config["tango_host"]:
        os.environ["TANGO_HOST"] = config["tango_host"]
    if config["epics_ca_addr_list"]:
        os.environ["EPICS_CA_ADDR_LIST"] = config["epics_ca_addr_list"]
        os.environ["EPICS_CA_AUTO_ADDR_LIST"] = "NO"
    result = []
    for i, item in enumerate(config["resonators"]):
        if item["type"] == "tango":
            from trainer.tango_res import TangoResonator
            res = TangoResonator(item["prefix"], config["vac_coeff"])
        elif item["type"] == "epics":
            from trainer.epics_res import EpicsResonator
            res = EpicsResonator(item.get("prefix", ""), config["vac_coeff"], pv=item.get("pv"))
        else:
            raise ValueError(f'Резонатор «{item["name"]}»: неизвестный type "{item["type"]}" (нужен "tango" или "epics")')
        res.read_only = read_only
        result.append((item["name"], res))
    return result


def show_error(kind, value, tb):
    text = "".join(traceback.format_exception(kind, value, tb))
    path = os.path.join(os.path.dirname(cfg.PATH), "error.log")
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}\n{text}\n")
    except OSError:
        pass
    if QtWidgets.QApplication.instance():
        QtWidgets.QMessageBox.critical(None, "Ошибка", f"{value}\n\nПодробности: {path}")
    else:
        print(text, file=sys.stderr)


def choose_stack():
    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, "Тренировка резонаторов",
                                "С какой системой управления работаем?")
    box.setInformativeText("Настройки берутся из " + " / ".join(cfg.STACK_FILES.values())
                           + " рядом с программой (нет файла - создастся).")
    buttons = {box.addButton(name, QtWidgets.QMessageBox.AcceptRole): kind
               for kind, name in (("tango", "Tango"), ("epics", "EPICS"))}
    box.addButton("Выход", QtWidgets.QMessageBox.RejectRole)
    view = QtWidgets.QCheckBox("Только просмотр (графики и значения, без управления)")
    box.setCheckBox(view)
    box.exec_()
    return buttons.get(box.clickedButton()), view.isChecked()


if __name__ == "__main__":
    sys.excepthook = show_error
    CRASH_LOG = open(os.path.join(cfg.BASE, "crash.log"), "a", encoding="utf-8")
    faulthandler.enable(CRASH_LOG)
    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling, True)
    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_UseHighDpiPixmaps, True)
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("Тренировка резонаторов")
    app.setWindowIcon(QtGui.QIcon(style.app_icon()))
    read_only = False
    if len(sys.argv) > 1:
        config, message = cfg.load(sys.argv[1])
    else:
        kind, read_only = choose_stack()
        if kind is None:
            sys.exit(0)
        config, message = cfg.load(os.path.join(cfg.BASE, cfg.STACK_FILES[kind]), kind)
    window = MainWindow(make_resonators(config, read_only), config, message, read_only)
    window.resize(900, 260)
    window.show()
    sys.exit(app.exec_())
