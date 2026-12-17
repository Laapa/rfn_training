"""Отдельное окно «Вакуум от напряжения» (открывается кнопкой из окна резонатора)."""
import math
from datetime import datetime

import pyqtgraph as pg
from PyQt5 import QtWidgets


class VacAxis(pg.AxisItem):
    """Ось вакуума в лог-шкале: деления 1-2-5 в каждой декаде, подписи вида 2e-09.
    Стандартная лог-ось pyqtgraph на узком диапазоне лепит подписи друг на друга."""
    def logTickValues(self, minVal, maxVal, size, stdTicks):
        levels = [[], [], []]   # главные: 1 / средние: 2, 5 / мелкие: остальные
        for d in range(math.floor(minVal), math.ceil(maxVal) + 1):
            for m in range(1, 10):
                v = d + math.log10(m)          # в лог-режиме ось хранит log10 значения
                if minVal <= v <= maxVal:
                    levels[0 if m == 1 else 1 if m in (2, 5) else 2].append(v)
        return [(1.0, levels[0]), (0.3, levels[1]), (0.1, levels[2])]

    def tickStrings(self, values, scale, spacing):
        if not self.logMode:                      # обычная шкала - обычные подписи
            return super().tickStrings(values, scale, spacing)
        return [f"{10 ** v:.0e}" for v in values]


TURN_KV = 0.1   # ручной режим: U ушла назад от крайней точки больше чем на столько - проход сменился (шум не в счёт)
MAX_PATH = 50000  # точек в линии одного прохода (проход в ручном режиме может длиться сутками)


class VacUWindow(QtWidgets.QWidget):
    """Все точки (уставка U, вакуум) с запуска программы - и когда окно закрыто тоже.
    Одинаковые на глаз точки (та же U с точностью 0.01 кВ, тот же вакуум с точностью ~1%) храним один раз:
    картинка та же, а точек тысячи, а не сотни тысяч - окно не тормозит хоть через неделю.
    Сами значения каждую секунду - в .dat.
    Последний проход снизу вверх - красным, последний сверху вниз - синим, всё остальное - жёлтым.
    Последние проходы - ещё и линией в порядке времени: видно, где стояли (вертикальный «спуск» вакуума)
    и где откатывались назад. Аппроксимации нет: вакуум - не функция от U, на одной U он то плохой, то хороший."""
    def __init__(self, name):
        super().__init__()
        self.setWindowTitle(f"{name} - вакуум от напряжения")
        self.resize(700, 450)
        self.points = set()     # (U*100, log10(вакуума)*200) - округлённые до целых
        self.up, self.down = [], []   # те же точки последнего прохода вверх / вниз, по порядку времени
        self.dir = 0            # куда идём сейчас: +1 вверх, -1 вниз, 0 - пока не ясно
        self.pass_no = None     # номер прохода у автомата (новый запуск AUTO, сброс пилы)
        self.extreme = None     # ручной режим: самая дальняя U в сторону движения
        self.changed = False
        self.plot = pg.PlotWidget(axisItems={"left": VacAxis("left")})
        self.plot.setTitle("Vacuum (torr) vs Voltage (kV)", color="y", size="12pt")
        self.plot.setLogMode(y=True)
        self.plot.showGrid(x=True, y=True)
        self.plot.addLegend(offset=(-10, 10))
        self.curve = self.plot.plot(pen=None, symbol="o", symbolSize=3,
                                    symbolPen=None, symbolBrush="y", name="раньше")
        self.curve_down = self.plot.plot(pen=pg.mkPen((60, 140, 255, 160), width=1), symbol="o", symbolSize=4,
                                         symbolPen=None, symbolBrush=(60, 140, 255), name="последний вниз")
        self.curve_up = self.plot.plot(pen=pg.mkPen((255, 40, 40, 160), width=1), symbol="o", symbolSize=4,
                                       symbolPen=None, symbolBrush=(255, 40, 40), name="последний вверх")
        self.info = QtWidgets.QLabel()
        clear = QtWidgets.QPushButton("Очистить график")
        clear.clicked.connect(self.clear)
        bottom = QtWidgets.QHBoxLayout()
        bottom.addWidget(self.info, stretch=1)
        bottom.addWidget(clear)
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(self.plot)
        lay.addLayout(bottom)
        self.started = datetime.now()

    def add(self, u, vac, direction=0, pass_no=None):
        """Точки копятся всегда, даже когда окно закрыто; рисуем - только если открыто.
        direction (+1/-1) и pass_no даёт автомат в AUTO; в ручном (direction=0) направление
        угадываем сами по тому, куда движется U."""
        self.track(u, direction, pass_no)
        if vac > 0:
            point = (round(u * 100), round(math.log10(vac) * 200))
            if point not in self.points:
                self.points.add(point)
                self.changed = True
            path = self.up if self.dir > 0 else self.down if self.dir < 0 else None
            if path is not None and (not path or path[-1] != point):   # стоим на месте - не дублируем
                path.append(point)
                if len(path) > MAX_PATH:
                    del path[:len(path) - MAX_PATH]
                self.changed = True
        if self.isVisible() and self.changed:
            self.redraw()

    def track(self, u, direction, pass_no):
        """Следим за направлением. Начался новый проход вверх - красные точки заново, вниз - синие."""
        if direction:       # AUTO: направление и номер прохода знает автомат (откат при Very Bad - не разворот)
            new = direction != self.dir or pass_no != self.pass_no
            self.pass_no = pass_no
            self.extreme = u
        else:               # ручной: разворот - когда U ушла назад от крайней точки больше чем на TURN_KV
            if self.extreme is None:
                self.extreme = u
            direction = self.dir
            if u - self.extreme >= TURN_KV and self.dir != +1:
                direction = +1
            elif self.extreme - u >= TURN_KV and self.dir != -1:
                direction = -1
            new = direction != self.dir
            if new or (direction > 0 and u > self.extreme) or (direction < 0 and u < self.extreme):
                self.extreme = u
        if new:
            if direction > 0:
                self.up = []
            elif direction < 0:
                self.down = []
            self.changed = True
        self.dir = direction

    def redraw(self):
        self.changed = False
        for curve, pts in ((self.curve, self.points), (self.curve_up, self.up), (self.curve_down, self.down)):
            pts = list(pts)
            curve.setData([p[0] / 100 for p in pts], [10 ** (p[1] / 200) for p in pts])
        self.info.setText(f"с {self.started:%Y-%m-%d %H:%M}, точек: {len(self.points)}")

    def showEvent(self, event):
        super().showEvent(event)
        self.redraw()

    def clear(self):
        self.points = set()
        self.up, self.down = [], []
        self.started = datetime.now()
        self.redraw()
