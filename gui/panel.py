import dataclasses
import math
import os
import re
import time
from datetime import datetime

import pyqtgraph as pg
from PyQt5 import QtWidgets, QtCore

from gui import style
from gui.sound import fanfare
from gui.vac_u import VacAxis, VacUWindow
from gui import views
from gui.views import ValueView, LedView, command_button
from gui.widgets import Lamp, StepField, method_icon
from trainer import config as config_file
from trainer.core import UP, DOWN, ZONE, SAW, MANUAL
from trainer.datafile import DataFile
from trainer.worker import Worker

STATE_TEXT = {
    "MANUAL": "Ручной режим",
    "WAIT_GOOD": "Ждём Good",
    "DELAY": "Отсчёт dt",
    "BACKOFF": "Отступили, ждём Good / Timeout",
}
DAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
METHODS = ((UP, "up", "Вверх"), (DOWN, "down", "Вниз"),
           (ZONE, "zone", "Zone (туда-обратно)"), (SAW, "saw", "Пила"))
THRESHOLDS = (("very_bad", "Vac2", "отказ", "orange"), ("bad", "Vac1", "стоп", "red"),
              ("good", "Vac0", "Good", "green"))


def fmt(x, f="{:.2f}"):
    return "—" if x is None else f.format(x)


def nan(x):
    return math.nan if x is None else x


def vac_color(vac, s):
    if vac >= s.very_bad:
        return style.color("magenta")
    if vac >= s.bad:
        return style.color("red")
    if vac <= s.good:
        return style.color("green")
    return ""


def group_box(title, layout):
    box = QtWidgets.QGroupBox(title)
    box.setLayout(layout)
    return box


class ResonatorPanel(QtWidgets.QWidget):
    log_signal = QtCore.pyqtSignal(str)

    def __init__(self, name, trainer, config, item=None, read_only=False):
        super().__init__()
        read_only = read_only or not getattr(trainer.res, "can_train", True)
        self.setWindowTitle(name + (" - только просмотр" if read_only else ""))
        self.read_only = read_only
        self.name = name
        self.tr = trainer
        self.log_signal.connect(self.show_log)
        self.tr.log = self.add_log
        self.worker = Worker(trainer, config["tick_ms"])
        self.cfg = config
        self.item = item if item is not None else {}
        self.u_text = "—"
        self.shown_auto = None
        self.link_ok = True
        self.t, self.u_hist, self.u_set_hist, self.vac_hist = [], [], [], []
        folder = re.sub(r'[\\/:*?"<>|]', "_", name)
        self.file = DataFile(os.path.join(config["data_dir"], folder))
        self.vac_u = VacUWindow(name)
        s, res = trainer.s, trainer.res

        top = QtWidgets.QHBoxLayout()
        self.leds = {}
        for key, text, attr in (("on", "Вкл", "State"), ("rdy", "RDY", "ModSt"),
                                ("agc_u", "АРУ U", "ModU"), ("agc_i", "АРУ I", "ModI")):
            self.leds[key] = LedView(res, "mod", attr)
            top.addWidget(self.leds[key])
            top.addWidget(QtWidgets.QLabel(text))
            top.addSpacing(10)
        self.alarm = Lamp()
        self.alarm.setToolTip("Авария не горит")
        top.addWidget(self.alarm)
        top.addWidget(QtWidgets.QLabel("Авария"))
        top.addStretch()
        for text, cmd, func in (("Вкл", "ModOn", res.mod_on), ("Выкл", "ModOff", res.mod_off),
                                ("Сброс", "RstAll", res.reset_all)):
            b = command_button(text, lambda f=func, c=cmd: self.worker.do(self.command, f, c), self.add_log)
            top.addWidget(b)
            if read_only:
                b.hide()

        self.values = {}
        vals = QtWidgets.QGridLayout()
        vals.setHorizontalSpacing(14)
        for col, (key, text, dev, attr, fmt) in enumerate((
                ("u", "Ucav, кВ", "mod", "Ucav", "{:.2f}"), ("i", "Iфид, А", "mod", "Ifid", "{:.2f}"),
                ("p_fwd", "Pпад, кВт", "sspa", "SspaPforw", "{:.2f}"),
                ("p_ref", "Pотр, кВт", "sspa", "SspaPrefl", "{:.2f}"),
                ("vac", "Vac, Торр", "cav", "Vac", "{:.1e}"))):
            self.values[key] = ValueView(res, dev, attr, fmt)
            vals.addWidget(QtWidgets.QLabel(text), 0, col)
            vals.addWidget(self.values[key], 1, col)
        self.u_field = StepField(0.0, "", self.on_manual_u, step=0.5, fmt="{:.2f}")
        self.i_field = StepField(0.0, "", self.on_manual_i, step=0.1, fmt="{:.2f}")
        self.u_field.setToolTip("Уставка U резонатора (ручной режим)")
        self.i_field.setToolTip("Уставка тока фидера - и в ручном, и в AUTO")
        u_label, i_label = QtWidgets.QLabel("уставка U"), QtWidgets.QLabel("уставка I")
        vals.addWidget(u_label, 2, 0)
        vals.addWidget(self.u_field, 3, 0)
        vals.addWidget(i_label, 2, 1)
        vals.addWidget(self.i_field, 3, 1)
        vals.setColumnStretch(5, 1)
        box_vals = group_box("Значения", vals)

        grid = QtWidgets.QGridLayout()
        self.fields = {}
        for r, (attr, text, unit, step, fmt) in enumerate((
                ("high", "Umax", "кВ", 0.5, "{:.2f}"), ("low", "Umin", "кВ", 0.5, "{:.2f}"),
                ("step", "dU (шаг)", "кВ", 0.1, "{:.2f}"), ("response_delay", "dt", "с", 1, "{:g}"),
                ("timeout", "Timeout", "с", 1, "{:g}"))):
            self.fields[attr] = StepField(getattr(s, attr), unit,
                                          lambda v, a=attr: self.set_param(a, v), step=step, fmt=fmt)
            grid.addWidget(QtWidgets.QLabel(text), r, 0)
            grid.addWidget(self.fields[attr], r, 1)
        self.fields["response_delay"].setToolTip("Response Delay: пауза перед шагом при хорошем вакууме")
        self.fields["timeout"].setToolTip("Timeout: сколько ждать Good после отступа, прежде чем отступить ещё")
        self.box_train = group_box("Тренировка", grid)

        grid = QtWidgets.QGridLayout()
        for r, (attr, text, hint, color) in enumerate(THRESHOLDS):
            label = QtWidgets.QLabel(f"{text} <span style='color:gray'>({hint})</span>")
            self.fields[attr] = StepField(getattr(s, attr), "Торр", lambda v, a=attr: self.set_param(a, v),
                                          fmt="{:.1e}", log_step=True)
            self.fields[attr].edit.setStyleSheet(f"color: {style.color(color)}")
            grid.addWidget(label, r, 0)
            grid.addWidget(self.fields[attr], r, 1)
        self.toggle = QtWidgets.QCheckBox("AUTO (автоматическая тренировка)")
        self.toggle.clicked.connect(self.on_auto)
        self.lamp_auto = Lamp()
        self.btn_start = QtWidgets.QPushButton("Start")
        self.btn_stop = QtWidgets.QPushButton("Stop")
        self.btn_rev = QtWidgets.QPushButton("Reverse")
        self.btn_start.clicked.connect(lambda: self.worker.do(self.tr.set_paused, False))
        self.btn_stop.clicked.connect(lambda: self.worker.do(self.tr.set_paused, True))
        self.btn_rev.clicked.connect(lambda: self.worker.do(self.tr.reverse))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.toggle)
        row.addStretch()
        grid.addLayout(row, 3, 0, 1, 2)
        row = QtWidgets.QHBoxLayout()
        for w in (self.lamp_auto, self.btn_start, self.btn_stop, self.btn_rev):
            row.addWidget(w)
        grid.addLayout(row, 4, 0, 1, 2)
        box_vac = group_box("Вакуум", grid)

        lay = QtWidgets.QVBoxLayout()
        self.methods = QtWidgets.QButtonGroup(self)
        self.method_buttons = {}
        for seq, icon, text in METHODS:
            b = QtWidgets.QRadioButton(text)
            b.setIcon(method_icon(icon))
            b.setIconSize(QtCore.QSize(44, 20))
            b.setChecked(s.sequence == seq)
            b.toggled.connect(lambda on, q=seq: on and self.on_sequence(q))
            self.methods.addButton(b)
            self.method_buttons[seq] = b
            lay.addWidget(b)
        lay.addStretch()
        box_method = group_box("Метод", lay)

        controls = QtWidgets.QHBoxLayout()
        for box in (self.box_train, box_vac, box_method):
            controls.addWidget(box, alignment=QtCore.Qt.AlignTop)
        controls.addStretch(1)

        self.plot_u = pg.PlotWidget(axisItems={"bottom": pg.DateAxisItem()})
        self.plot_u.setTitle("Ucav (kV)", color="y", size="10pt")
        self.plot_u.addLegend(offset=(10, 5))
        self.curve_u = self.plot_u.plot(pen=pg.mkPen((255, 0, 0)), name="Ucav", connect="finite")
        self.curve_u_set = self.plot_u.plot(pen=pg.mkPen("y", style=QtCore.Qt.DashLine), name="уставка",
                                            connect="finite")
        self.plot_vac = pg.PlotWidget(axisItems={"bottom": pg.DateAxisItem(), "left": VacAxis("left")})
        self.plot_vac.setTitle("Vac (torr)", color="y", size="10pt")
        self.plot_vac.setLogMode(y=True)
        self.curve_vac = self.plot_vac.plot(pen=pg.mkPen((255, 0, 0)))
        self.lines = {}
        for attr, _, _, color in THRESHOLDS:
            self.lines[attr] = pg.InfiniteLine(angle=0, pen=pg.mkPen(style.color(color), width=2,
                                                                      style=QtCore.Qt.DashLine))
            self.plot_vac.addItem(self.lines[attr])
        for p in (self.plot_u, self.plot_vac):
            p.showGrid(x=True, y=True, alpha=0.2)
            p.setClipToView(True)
            p.setDownsampling(auto=True)
            p.setMinimumHeight(100)
        self.plot_vac.setXLink(self.plot_u)
        btn_vu = QtWidgets.QPushButton("V(U) ↗")
        btn_vu.setToolTip("Вакуум от напряжения - в отдельном окне")
        btn_vu.clicked.connect(lambda: (self.vac_u.show(), self.vac_u.raise_()))
        plots = QtWidgets.QVBoxLayout()
        head = QtWidgets.QHBoxLayout()
        head.addWidget(btn_vu)
        head.addStretch()
        plots.addLayout(head)
        plots.addWidget(self.plot_u, stretch=1)
        plots.addWidget(self.plot_vac, stretch=1)
        box_plots = group_box("Графики", plots)

        self.state_lbl = QtWidgets.QLabel()
        self.msg = QtWidgets.QLabel()
        self.msg.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self.clock = QtWidgets.QLabel()
        status = QtWidgets.QHBoxLayout()
        status.addWidget(self.state_lbl)
        status.addSpacing(12)
        status.addWidget(self.msg, stretch=1)
        status.addWidget(self.clock)

        main = QtWidgets.QVBoxLayout(self)
        main.setContentsMargins(8, 6, 8, 4)
        main.setSpacing(6)
        if read_only:
            for w in (u_label, i_label, self.u_field, self.i_field, self.box_train, box_vac, box_method):
                w.hide()
        main.addLayout(top)
        main.addWidget(box_vals)
        main.addLayout(controls)
        main.addWidget(box_plots, stretch=1)
        main.addLayout(status)
        self.add_log(f"Запись в файл {self.short_name()}")
        if hasattr(res, "model") and not views.TAURUS:
            self.add_log("Taurus не установлен - значения без Taurus (pip install -r requirements.txt)")
        self.worker.start()


    def add_log(self, msg):
        self.log_signal.emit(msg)

    def show_log(self, msg):
        self.msg.setText(f"{time.strftime('%H:%M:%S')}  {msg}")
        self.file.log(msg)

    def short_name(self):
        folder, name = os.path.split(self.file.name)
        return os.path.join(os.path.basename(folder), name)

    def save_settings(self):
        s = dataclasses.asdict(self.tr.s)
        s.pop("u_limit")
        self.item["settings"] = s
        try:
            config_file.save(self.cfg)
        except OSError as e:
            self.add_log(f"Не удалось сохранить настройки: {e}")

    def set_param(self, attr, value):
        error = dataclasses.replace(self.tr.s, **{attr: value}).check()
        if error:
            self.add_log(error)
            return False
        setattr(self.tr.s, attr, value)
        self.add_log(f"{attr} = {value:g}")
        self.save_settings()
        return True

    def on_auto(self, checked):
        if checked:
            self.worker.do(lambda: self.tr.enable(self.worker.now()))
        else:
            self.worker.do(self.tr.disable)

    def on_sequence(self, seq):
        if self.tr.s.sequence != seq:
            self.worker.do(self.tr.set_sequence, seq)
            self.tr.s.sequence = seq
            self.add_log(f"Метод: {seq}")
            self.save_settings()

    def on_manual_u(self, value):
        if self.tr.state != MANUAL or value > self.tr.s.u_limit:
            return False

        def write():
            if self.tr.state != MANUAL:
                return
            try:
                self.tr.res.set_voltage(value)
                self.add_log(f"Вручную: U = {value:.2f} кВ")
            except Exception as e:
                self.add_log(f"Уставка U не записалась: {e}")
        self.worker.do(write)

    def on_manual_i(self, value):
        if value > self.cfg["i_max_a"]:
            return False

        def write():
            try:
                self.tr.res.set_current(value)
                self.add_log(f"I фидера = {value:.2f} А")
            except Exception as e:
                self.add_log(f"Уставка I не записалась: {e}")
        self.worker.do(write)


    def update_view(self):
        tr, s = self.tr, self.tr.s
        auto = tr.state != MANUAL
        t = datetime.now()
        self.clock.setText(t.strftime("%Y-%m-%d %H:%M:%S ") + DAYS[t.weekday()])
        self.show_mode(auto)
        if not self.worker.busy() and self.toggle.isChecked() != auto:
            self.toggle.setChecked(auto)
            if not auto and tr.finished:
                fanfare(self.cfg["data_dir"])
                tr.finished = False

        snap = self.worker.snapshot
        if snap is None:
            return
        e = snap.error
        if not e and time.monotonic() - snap.stamp > max(5.0, 5 * self.worker.period):
            e = "устройство не отвечает"
        if e:
            self.set_alarm(f"Нет связи с устройством: {e}")
            for v in self.values.values():
                v.set("—")
            if self.link_ok:
                self.add_log(f"Нет связи с устройством: {e}")
                self.link_ok = False
            self.u_text = "нет связи"
            return
        if not self.link_ok:
            self.add_log("Связь с устройством восстановлена")
            self.link_ok = True
        m, u_set, current = snap.m, snap.u_set, snap.current
        u_shown = u_set if u_set is not None else m["u"]
        self.u_text = fmt(u_shown)
        vac = tr.vacuum
        if not auto and not self.worker.busy() and u_set is not None:
            tr.sync_direction(u_set)

        v = self.values
        v["u"].set(fmt(m["u"]))
        v["i"].set(fmt(m["i"]))
        v["p_fwd"].set(fmt(m["p_fwd"]))
        v["p_ref"].set(fmt(m["p_ref"]))
        v["vac"].set(f"{vac:.1e}")
        v["vac"].color(vac_color(vac, s))
        v["p_ref"].color(style.color("red") if (m["p_ref"] or 0) > self.cfg["u_otr_max"] else "")

        self.leds["on"].set("green" if m["rf_on"] else "gray")
        self.leds["rdy"].set("gray" if m["ready"] is None else "green" if m["ready"] else "red")
        self.leds["agc_u"].set("green" if m["agc_u"] else "gray")
        self.leds["agc_i"].set("green" if m["agc_i"] else "gray")
        self.set_alarm("Сработала блокировка (FAULT)" if m["fault"] else tr.error)

        if not self.u_field.edit.hasFocus() and u_set is not None:
            self.u_field.set_value(u_set)
        if not self.i_field.edit.hasFocus() and current is not None:
            self.i_field.set_value(current)
        b = self.method_buttons.get(s.sequence)
        if b and not b.isChecked():
            b.blockSignals(True)
            b.setChecked(True)
            b.blockSignals(False)
        self.state_lbl.setText("Только просмотр" if self.read_only else ("▲ " if tr.direction > 0 else "▼ ") + f"{tr.start:g} → {tr.stop:g} кВ · "
                               + ("Пауза · " if auto and tr.paused else "")
                               + ("Нет готовности, ждём · " if auto and tr.not_ready else "")
                               + STATE_TEXT[tr.state])

        self.file.write(m, vac, u_set, current, "AUTO" if auto else "MANUAL")

        n = self.cfg["history_s"]
        self.t = (self.t + [time.time()])[-n:]
        self.u_hist = (self.u_hist + [nan(m["u"])])[-n:]
        self.u_set_hist = (self.u_set_hist + [nan(u_set)])[-n:]
        self.vac_hist = (self.vac_hist + [vac])[-n:]
        self.curve_u.setData(self.t, self.u_hist)
        self.curve_u_set.setData(self.t, self.u_set_hist)
        self.curve_vac.setData(self.t, self.vac_hist)
        for attr, line in self.lines.items():
            line.setValue(math.log10(getattr(s, attr)))
        if u_shown is not None:
            self.vac_u.add(u_shown, vac)

    def command(self, func, cmd):
        try:
            func()
        except Exception as e:
            self.add_log(f"Команда {cmd} не прошла: {e}")
            return
        if cmd == "RstAll":
            self.tr.error = ""

    def set_alarm(self, reason):
        self.alarm.set("red" if reason else "gray")
        self.alarm.setToolTip(reason or "Авария не горит")

    def show_mode(self, auto):
        tr = self.tr
        self.lamp_auto.set("green" if auto and not (tr.paused or tr.not_ready) else "red")
        if auto == self.shown_auto:
            return
        self.shown_auto = auto
        self.box_train.setTitle("Тренировка (AUTO)" if auto else "Тренировка")
        for b in (self.btn_start, self.btn_stop, self.btn_rev):
            b.setEnabled(auto)
        self.u_field.setEnabled(not auto)
