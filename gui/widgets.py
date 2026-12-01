import math

from PyQt5 import QtWidgets, QtCore, QtGui

from gui.style import LAMP

MONO = QtGui.QFont("Consolas", 11)


class Lamp(QtWidgets.QLabel):
    def __init__(self):
        super().__init__()
        self.setFixedSize(16, 16)
        self.set("gray")

    def set(self, name):
        self.setStyleSheet(f"background: {LAMP[name]}; border-radius: 8px; border: 1px solid #555;")


class StepField(QtWidgets.QWidget):
    def __init__(self, value, unit, on_change, step=1.0, fmt="{:g}", log_step=False, width=80):
        super().__init__()
        self.on_change, self.step, self.fmt, self.log_step = on_change, step, fmt, log_step
        self.edit = QtWidgets.QLineEdit()
        self.edit.setFixedWidth(width)
        self.edit.setFont(MONO)
        self.edit.setAlignment(QtCore.Qt.AlignRight)
        self.edit.returnPressed.connect(self.from_text)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        for sign, text in ((-1, "−"), (+1, "+")):
            b = QtWidgets.QPushButton(text)
            b.setFixedSize(24, 22)
            b.setAutoRepeat(True)
            b.clicked.connect(lambda _, k=sign: self.nudge(k))
            lay.addWidget(b)
            if sign < 0:
                lay.addWidget(self.edit)
        if unit:
            lay.addWidget(QtWidgets.QLabel(unit))
        self.set_value(value)

    def set_value(self, value):
        self.value = value
        self.edit.setText(self.fmt.format(value))

    def nudge(self, sign):
        if self.log_step:
            step = 10 ** (math.floor(math.log10(self.value)) - 1) if self.value > 0 else 1e-10
        else:
            step = self.step
        self.apply(self.value + sign * step)

    def from_text(self):
        try:
            self.apply(float(self.edit.text().replace(",", ".")))
        except ValueError:
            self.set_value(self.value)

    def apply(self, value):
        value = float(f"{max(value, 0.0):.6g}")
        if self.on_change(value) is False:
            self.set_value(self.value)
        else:
            self.set_value(value)


def method_icon(kind, w=44, h=20):
    shapes = {"up": [(0, 1), (1, 0)], "down": [(0, 0), (1, 1)],
              "zone": [(0, 1), (0.5, 0), (1, 1)],
              "saw": [(0, 1), (0.45, 0), (0.45, 1), (0.9, 0), (0.9, 1)]}
    pix = QtGui.QPixmap(w, h)
    pix.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setPen(QtGui.QPen(QtGui.QColor("black"), 1.5))
    pts = [QtCore.QPointF(2 + x * (w - 4), 2 + y * (h - 4)) for x, y in shapes[kind]]
    p.drawPolyline(QtGui.QPolygonF(pts))
    p.end()
    return QtGui.QIcon(pix)
