"""Запуск программы.
    python main.py                      - спросит «Tango или EPICS?» и возьмёт tango_config.json / epics_config.json
    python main.py мой_стенд.json       - конкретный файл настроек, без вопроса
"""
import faulthandler
import os
import signal
import sys
import traceback
from datetime import datetime

from PyQt5 import QtWidgets, QtCore, QtGui

from gui import style
from gui.main_window import MainWindow
from trainer import config as cfg


def make_resonators(config, read_only=False):
    """Резонаторы из файла настроек: у каждого свой "type" - "tango" или "epics" (можно вперемешку).
    read_only - «Только просмотр»: переходники отказываются что-либо писать в стенд."""
    if config["tango_host"]:
        os.environ["TANGO_HOST"] = config["tango_host"]
    if config["epics_ca_addr_list"]:            # где искать IOC (до первого обращения к EPICS!)
        os.environ["EPICS_CA_ADDR_LIST"] = config["epics_ca_addr_list"]
        os.environ["EPICS_CA_AUTO_ADDR_LIST"] = "NO"
    result = []
    for i, item in enumerate(config["resonators"]):
        if item["type"] == "tango":
            from trainer.tango_res import TangoResonator   # PyTango нужен только для железа
            res = TangoResonator(item["prefix"], config["vac_coeff"])
        elif item["type"] == "epics":
            from trainer.epics_res import EpicsResonator   # pyepics нужен только для EPICS
            res = EpicsResonator(item.get("prefix", ""), config["vac_coeff"], pv=item.get("pv"))
        else:
            raise ValueError(f'Резонатор «{item["name"]}»: неизвестный type "{item["type"]}" (нужен "tango" или "epics")')
        res.read_only = read_only
        result.append((item["name"], res))
    return result


def show_error(kind, value, tb):
    """Любая непойманная ошибка: в exe нет консоли, поэтому пишем её в error.log рядом с настройками
    и показываем окно. Заодно PyQt5 не закрывает программу молча из-за ошибки в обработчике кнопки."""
    if issubclass(kind, KeyboardInterrupt):     # Ctrl+C - не ошибка, а просьба выйти
        app = QtWidgets.QApplication.instance()
        if app:
            app.quit()
        return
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


def install_ctrl_c(window=None):
    """Ctrl+C в терминале. Пока Qt крутит свой цикл (код на C++), Python не замечает сигнал - заметит,
    только когда сам выполнит хоть строчку. Поэтому:
      - таймер раз в 0.2 с даёт Python «проснуться» и увидеть Ctrl+C;
      - до главного окна (интро, вопрос Tango/EPICS) - выходим сразу, сохранять ещё нечего;
      - с главным окном - как крестик «Обзора», но без вопроса: настройки сохраняем и выходим."""
    if window is None:
        signal.signal(signal.SIGINT, lambda *_: os._exit(130))
        wake = QtCore.QTimer(QtWidgets.QApplication.instance())
        wake.timeout.connect(lambda: None)
        wake.start(200)
    else:
        signal.signal(signal.SIGINT, lambda *_: window.quit_now())


def choose_stack():
    """Окно при запуске: с какой системой управления работаем и только ли смотрим.
    Возвращает ("tango" | "epics" | None (выход), только_просмотр)."""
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
    # «Жёсткое» падение внутри библиотеки на C (Python не успевает показать ошибку, окно просто исчезает):
    # хотя бы место падения - в crash.log рядом с программой
    CRASH_LOG = open(os.path.join(cfg.BASE, "crash.log"), "a", encoding="utf-8")
    faulthandler.enable(CRASH_LOG)
    # Масштаб Windows (125%, 150%, 4K): без этих строк PyQt5 рисует мелко или мыльно.
    # Ставятся ДО создания QApplication.
    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling, True)
    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_UseHighDpiPixmaps, True)
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("Тренировка резонаторов")
    app.setWindowIcon(QtGui.QIcon(style.app_icon()))
    install_ctrl_c()
    if cfg.intro_enabled(sys.argv[1] if len(sys.argv) > 1 else None):
        from gui.intro import play
        play()                                   # 3 с, клик или клавиша - пропустить
    read_only = False
    if len(sys.argv) > 1:                        # файл указан явно - без вопроса
        config, message = cfg.load(sys.argv[1])
    else:
        kind, read_only = choose_stack()
        if kind is None:
            sys.exit(0)
        config, message = cfg.load(os.path.join(cfg.BASE, cfg.STACK_FILES[kind]), kind)
    window = MainWindow(make_resonators(config, read_only), config, message, read_only)
    window.resize(900, 260)   # окна резонаторов встают в половины экрана сами
    window.show()
    install_ctrl_c(window)
    sys.exit(app.exec_())
