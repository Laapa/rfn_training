"""Интро при запуске: герб ИЯФ собирается за 3 секунды.

    0.05-1.1 с  три полосы (пучки) по очереди «проезжают» слева направо
    0.9-1.6 с   из точки встречи пучков вырастают лучи вспышки
    2.4-3.0 с   всё плавно гаснет

Клик или любая клавиша - пропустить. Отключить: "intro": false в файле настроек.
Герб - многоугольники, обведённые по картинке герба (координаты картинки 592 x 709),
поэтому отдельный файл с картинкой не нужен ни в программе, ни в exe.
"""
from PyQt5 import QtWidgets, QtCore, QtGui

COLOR = QtGui.QColor("#2221C4")
DURATION = 3.0
SIZE = (592, 709)                 # координаты многоугольников
CENTER = QtCore.QPointF(302, 418)  # точка встречи пучков - отсюда растут лучи

STRIPES = (                       # верхняя, нижняя, правая - в таком порядке и «проезжают»
    [(2, 263), (25, 263), (158, 423), (436, 423), (591, 668), (592, 708), (557, 708), (412, 473), (129, 472), (6, 273)],
    [(404, 483), (543, 708), (503, 707), (388, 521), (159, 521), (136, 485)],
    [(494, 423), (592, 584), (592, 645), (458, 435), (453, 423)],
)
BURST = [(296, 8), (326, 289), (414, 192), (367, 312), (547, 208), (344, 413), (261, 413),
         (36, 227), (234, 322), (224, 258), (274, 298)]


def polygon(points):
    return QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in points])


def seg(t, a, b):
    """Где мы внутри отрезка [a, b]: 0 - ещё не начали, 1 - закончили."""
    return min(1.0, max(0.0, (t - a) / (b - a)))


def out3(t):
    return 1 - (1 - t) ** 3


def out4(t):
    return 1 - (1 - t) ** 4


def in_out(t):
    return 2 * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 2 / 2


class Intro(QtWidgets.QWidget):
    """Белая карточка без рамки по центру экрана. Каждые ~16 мс рисуем кадр для текущего времени t."""
    def __init__(self, height=380):
        super().__init__(None, QtCore.Qt.FramelessWindowHint | QtCore.Qt.WindowStaysOnTopHint
                         | QtCore.Qt.SplashScreen)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground)   # скруглённые углы карточки
        self.scale = (height - 60) / SIZE[1]                     # герб с полями по 30 px
        self.resize(int(SIZE[0] * self.scale) + 120, height)
        self.stripes = [polygon(p) for p in STRIPES]
        self.burst = polygon(BURST)
        self.clock = QtCore.QElapsedTimer()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.next_frame)
        self.t = 0.0
        self.loop = None

    def run(self):
        """Показать и дождаться конца (или пропуска). Возвращается, когда интро закрыто."""
        screen = QtWidgets.QApplication.primaryScreen().availableGeometry()
        self.move(screen.center() - self.rect().center())
        self.show()
        self.clock.start()
        self.timer.start(16)
        self.loop = QtCore.QEventLoop()
        self.loop.exec_()

    def next_frame(self):
        self.t = self.clock.elapsed() / 1000
        if self.t >= DURATION:
            self.finish()
        else:
            self.update()

    def finish(self):
        self.timer.stop()
        self.close()
        if self.loop:
            self.loop.quit()

    def mousePressEvent(self, event):
        self.finish()

    def keyPressEvent(self, event):
        self.finish()

    def paintEvent(self, event):
        self.draw(QtGui.QPainter(self), self.t)

    def draw(self, p, t):
        """Один кадр для времени t (с). Отдельно от paintEvent - чтобы можно было нарисовать любой кадр в картинку."""
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor("white"))
        p.drawRoundedRect(QtCore.QRectF(self.rect()), 16, 16)

        fade = in_out(seg(t, 2.4, DURATION))           # в конце: гаснем и чуть приближаемся
        p.setOpacity(1 - fade)
        p.translate(self.width() / 2, self.height() / 2)
        p.scale(self.scale * (1 + 0.03 * fade), self.scale * (1 + 0.03 * fade))
        p.translate(-SIZE[0] / 2, -SIZE[1] / 2)
        p.setBrush(COLOR)

        for i, stripe in enumerate(self.stripes):      # полоса видна слева до x = доля * ширина
            share = out3(seg(t, 0.05 + 0.13 * i, 0.85 + 0.13 * i))
            if share > 0:
                p.save()
                p.setClipRect(QtCore.QRectF(0, 0, share * SIZE[0], SIZE[1]))
                p.drawPolygon(stripe)
                p.restore()

        grow = seg(t, 0.9, 1.6)                         # лучи: круг-окно растёт из точки встречи
        if grow > 0:
            p.save()
            k = 0.82 + 0.18 * out3(grow)               # и сами лучи чуть «вытягиваются»
            p.translate(CENTER)
            p.scale(k, k)
            p.translate(-CENTER)
            r = out4(grow) * 440
            clip = QtGui.QPainterPath()
            clip.addEllipse(CENTER, r, r)
            p.setClipPath(clip)
            p.drawPolygon(self.burst)
            p.restore()
        p.end()


def play():
    """Сыграть интро (QApplication уже должен быть создан)."""
    Intro().run()
