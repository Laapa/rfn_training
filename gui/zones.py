"""Окно «Зоны тренировки» - дополнение к AUTO (кнопка «Зоны…» в рамке «Метод» окна резонатора).

Резонатор уже тренирован, и где у него плохой вакуум, известно. Задаём эти участки (зоны):
в них автомат тренирует как обычно (шаг dU, ждём Good, dt), а между ними едет быстро и линейно
(«Переход», кВ за тик) и вакуум не смотрит. Работает во всех методах.

Окно только редактирует: настройки меняются по кнопке «Применить» (её проверяет Settings.check).
"""
import pyqtgraph as pg
from PyQt5 import QtWidgets

MAX_KV = 1e5          # просто чтобы спинбоксу было до чего листать: верхнего предела U у программы нет
COLS = ("От, кВ", "До, кВ", "Ширина, кВ")


def spin(value, step=0.5):
    box = QtWidgets.QDoubleSpinBox()
    box.setRange(0.0, MAX_KV)
    box.setDecimals(2)
    box.setSingleStep(step)
    box.setKeyboardTracking(False)      # пересчёт соседних ячеек - когда допечатал, а не на каждую цифру
    box.setValue(value)
    return box


class ZonesWindow(QtWidgets.QWidget):
    def __init__(self, name, settings, on_apply):
        """settings - текущие настройки (только читаем); on_apply(use_zones, zones, transit_step) ->
        "" если приняли, иначе текст ошибки."""
        super().__init__()
        self.setWindowTitle(f"{name} - зоны тренировки")
        self.resize(460, 520)
        self.s = settings
        self.on_apply = on_apply
        self.rows = []                  # [(spin_от, spin_до, spin_ширина), ...]

        hint = QtWidgets.QLabel("В зонах - обычная тренировка (dU, Good, dt). Между зонами - быстрый "
                                "линейный переход без контроля вакуума. Работает во всех методах.")
        hint.setWordWrap(True)
        self.enabled = QtWidgets.QCheckBox("Тренировать только в зонах")

        self.count = QtWidgets.QSpinBox()
        self.count.setRange(1, 50)
        self.count.valueChanged.connect(self.set_count)
        self.width_all = spin(1.0)
        btn_width = QtWidgets.QPushButton("Всем зонам")
        btn_width.setToolTip("Сделать все зоны такой ширины (начала зон не меняются)")
        btn_width.clicked.connect(self.apply_width_to_all)
        top = QtWidgets.QGridLayout()
        top.addWidget(QtWidgets.QLabel("Количество зон"), 0, 0)
        top.addWidget(self.count, 0, 1)
        top.addWidget(QtWidgets.QLabel("Ширина"), 1, 0)
        top.addWidget(self.width_all, 1, 1)
        top.addWidget(btn_width, 1, 2)
        top.setColumnStretch(3, 1)

        self.table = QtWidgets.QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)

        # картинка: где зоны на оси напряжения
        self.preview = pg.PlotWidget()
        self.preview.setFixedHeight(80)
        self.preview.hideAxis("left")
        self.preview.setMouseEnabled(x=False, y=False)
        self.preview.setYRange(0, 1)
        self.preview.setLabel("bottom", "U, кВ")

        self.transit = spin(settings.transit_step)
        self.transit.setMinimum(0.01)
        self.transit.setToolTip("На сколько кВ за тик (~1 с) двигаться между зонами. Вакуум при этом не смотрим")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Переход между зонами"))
        row.addWidget(self.transit)
        row.addWidget(QtWidgets.QLabel("кВ за тик"))
        row.addStretch()

        self.error = QtWidgets.QLabel()
        self.error.setStyleSheet("color: #dc2626")
        self.error.setWordWrap(True)
        btn_apply = QtWidgets.QPushButton("Применить")
        btn_apply.setDefault(True)
        btn_apply.clicked.connect(self.apply)
        btn_reset = QtWidgets.QPushButton("Отменить правки")
        btn_reset.setToolTip("Вернуть то, что применено сейчас")
        btn_reset.clicked.connect(self.load)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addWidget(self.error, stretch=1)
        buttons.addWidget(btn_reset)
        buttons.addWidget(btn_apply)

        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(hint)
        lay.addWidget(self.enabled)
        lay.addLayout(top)
        lay.addWidget(self.table, stretch=1)
        lay.addWidget(self.preview)
        lay.addLayout(row)
        lay.addLayout(buttons)
        self.load()

    # ------------------------------------------------------------ таблица

    def load(self):
        """Показать то, что сейчас в настройках (без зон - одна зона от Umin шириной 1 кВ для начала)."""
        s = self.s
        try:
            zones = sorted((float(lo), float(hi)) for lo, hi in s.zones)
        except (TypeError, ValueError):
            zones = []
        zones = zones or [(s.low, s.low + 1.0)]
        self.enabled.setChecked(s.use_zones)
        self.transit.setValue(s.transit_step)
        self.table.setRowCount(0)
        self.rows = []
        for lo, hi in zones:
            self.add_row(lo, hi)
        self.count.blockSignals(True)
        self.count.setValue(len(zones))
        self.count.blockSignals(False)
        self.error.clear()
        self.draw()

    def add_row(self, lo, hi):
        r = self.table.rowCount()
        self.table.insertRow(r)
        cells = (spin(lo), spin(hi), spin(hi - lo))
        for col, box in enumerate(cells):
            self.table.setCellWidget(r, col, box)
        cells[0].valueChanged.connect(lambda _, c=cells: self.changed(c, "lo"))
        cells[1].valueChanged.connect(lambda _, c=cells: self.changed(c, "hi"))
        cells[2].valueChanged.connect(lambda _, c=cells: self.changed(c, "width"))
        self.rows.append(cells)

    def changed(self, cells, what):
        """От и Ширина двигают До; До меняет Ширину. Остальные ячейки - без сигналов, чтобы не зациклиться."""
        lo, hi, width = cells
        for b in cells:
            b.blockSignals(True)
        if what == "hi":
            width.setValue(max(hi.value() - lo.value(), 0.0))
        else:
            hi.setValue(lo.value() + width.value())
        for b in cells:
            b.blockSignals(False)
        self.draw()

    def set_count(self, n):
        """Количество зон: лишние убираем с конца, новые ставим за последней (зазор = её ширина)."""
        while len(self.rows) > n:
            self.rows.pop()
            self.table.removeRow(self.table.rowCount() - 1)
        while len(self.rows) < n:
            lo, hi = self.zones()[-1] if self.rows else (self.s.low, self.s.low + 1.0)
            width = max(hi - lo, 0.5)
            self.add_row(hi + width, hi + 2 * width)
        self.draw()

    def apply_width_to_all(self):
        for cells in self.rows:
            cells[2].setValue(self.width_all.value())      # сигнал сам пересчитает «До»

    def zones(self):
        return [(cells[0].value(), cells[1].value()) for cells in self.rows]

    def draw(self):
        self.preview.clear()
        zones = self.zones()
        for lo, hi in zones:
            region = pg.LinearRegionItem((lo, hi), movable=False, brush=(255, 80, 80, 90))
            self.preview.addItem(region)
        if zones:
            lo, hi = min(z[0] for z in zones), max(z[1] for z in zones)
            pad = max((hi - lo) * 0.05, 0.5)
            self.preview.setXRange(lo - pad, hi + pad, padding=0)

    # ------------------------------------------------------------ применить

    def apply(self):
        error = self.on_apply(self.enabled.isChecked(), [list(z) for z in self.zones()], self.transit.value())
        self.error.setStyleSheet("color: " + ("#dc2626" if error else "#16a34a"))
        self.error.setText(error or "Применено")
