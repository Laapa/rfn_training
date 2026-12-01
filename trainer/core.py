from dataclasses import dataclass

UP, DOWN, ZONE = "Processing UP", "Processing DOWN", "ZONE"
SAW = "SAW (пила)"
EPS = 1e-3

MANUAL = "MANUAL"
WAIT_GOOD = "WAIT_GOOD"
DELAY = "DELAY"
BACKOFF = "BACKOFF"


@dataclass
class Settings:
    low: float = 5.0
    high: float = 25.0
    step: float = 0.5
    sequence: str = UP
    response_delay: float = 10.0
    timeout: float = 30.0
    good: float = 2e-9
    bad: float = 5e-9
    very_bad: float = 1e-8
    back_steps: int = 3
    u_limit: float = 30.0

    def check(self):
        if self.sequence not in (UP, DOWN, ZONE, SAW):
            return f"Неизвестный метод {self.sequence}"
        if self.step <= 0:
            return "Step должен быть больше 0"
        if self.low >= self.high:
            return "Low должен быть меньше High"
        if self.low < 0 or self.high > self.u_limit:
            return f"Low и High должны быть в пределах 0..{self.u_limit:g} кВ"
        if not 0 < self.good < self.bad < self.very_bad:
            return "Нужно 0 < Good < Bad < Very Bad"
        return ""


class Trainer:
    def __init__(self, resonator, settings, log=print):
        self.res = resonator
        self.s = settings
        self.log = log
        self.state = MANUAL
        self.direction = +1
        self.t_mark = 0.0
        self.finished = False
        self.vacuum = 0.0
        self.paused = False
        self.not_ready = False
        self.error = ""

    @property
    def start(self):
        return self.s.low if self.direction > 0 else self.s.high

    @property
    def stop(self):
        return self.s.high if self.direction > 0 else self.s.low

    def enable(self, now):
        s = self.s
        self.finished = False
        if s.check():
            self.log(s.check() + ", тренировка не запущена")
            return False
        u = self.res.read_setpoint()
        self.sync_direction(u)
        if s.sequence in (UP, DOWN) and self.at_or_past_stop(u):
            self.log(f"Уставка {u:.2f} кВ уже на Stop или за ним, тренировка не запущена")
            return False
        self.finished = False
        self.paused = False
        self.not_ready = False
        self.error = ""
        self.state = WAIT_GOOD
        self.log(f"AUTO: {s.sequence}, Start {self.start} кВ, Stop {self.stop} кВ")
        return True

    def disable(self):
        self.state = MANUAL
        self.log("MANUAL")

    def tick(self, now):
        try:
            self._tick(now)
        except Exception as e:
            if self.state != MANUAL:
                self.error = f"Ошибка связи: {e}"
                self.log(f"{self.error}. Тренировка остановлена")
                self.disable()

    def _tick(self, now):
        vac = self.res.read_vacuum()
        self.vacuum = vac
        if self.state == MANUAL:
            return
        s = self.s

        if vac >= s.very_bad and self.state != BACKOFF:
            self._step_back()
            self.state = BACKOFF
            self.t_mark = now
            return

        if not self.ready():
            if not self.not_ready:
                self.log("Нет готовности (ВЧ выключено) - автомат ждёт")
                self.not_ready = True
            return
        if self.not_ready:
            self.log("Готовность есть - автомат продолжает (снова ждём Good)")
            self.not_ready = False
            self.state = WAIT_GOOD

        if self.state == BACKOFF:
            if vac <= s.good:
                self.state = DELAY
                self.t_mark = now
            elif now - self.t_mark >= s.timeout:
                self._step_back()
                self.t_mark = now
            return

        if self.state == WAIT_GOOD:
            if vac <= s.good:
                self.state = DELAY
                self.t_mark = now
            return

        if vac >= s.bad:
            self.state = WAIT_GOOD
        elif now - self.t_mark >= s.response_delay and not self.paused:
            self._step_forward()

    def ready(self):
        read_ready = getattr(self.res, "read_ready", None)
        return read_ready() if read_ready else True

    def set_paused(self, paused):
        self.paused = paused
        self.log("Пауза" if paused else "Продолжаем")

    def set_sequence(self, seq):
        self.s.sequence = seq
        if seq in (UP, SAW):
            self.direction = +1
        elif seq == DOWN:
            self.direction = -1

    def reverse(self):
        s = self.s
        if s.sequence == UP:
            self.set_sequence(DOWN)
        elif s.sequence == DOWN:
            self.set_sequence(UP)
        elif s.sequence == ZONE:
            self.direction = -self.direction
        else:
            self.log("В режиме SAW разворота нет")
            return
        self.log(f"Reverse: теперь Stop {self.stop:g} кВ")


    def at_or_past_stop(self, u):
        return (u - self.stop) * self.direction >= -EPS

    def sync_direction(self, u):
        if self.s.sequence in (UP, SAW):
            self.direction = +1
        elif self.s.sequence == DOWN:
            self.direction = -1
        elif self.state == MANUAL:
            self.direction = +1 if u < self.s.high else -1

    def _step_forward(self):
        u = self.res.read_setpoint()
        self.sync_direction(u)
        self.state = WAIT_GOOD
        if not self.at_or_past_stop(u):
            u = u + self.direction * self.s.step
            if (u - self.stop) * self.direction > 0:
                u = self.stop
            self.res.set_voltage(u)
            self.log(f"Шаг -> {u:.2f} кВ")
            if self.s.sequence == SAW:
                return
        if self.at_or_past_stop(u):
            self._at_stop()

    def _at_stop(self):
        if self.s.sequence == ZONE:
            self.direction = -self.direction
            self.log(f"ZONE: разворот, теперь Stop {self.stop} кВ")
        elif self.s.sequence == SAW:
            self.res.set_voltage(self.start)
            self.log(f"Пила: сброс -> {self.start:g} кВ")
        else:
            self.finished = True
            self.log("Дошли до Stop")
            self.disable()

    def _step_back(self):
        u = self.res.read_setpoint()
        new = u - self.direction * self.s.step * self.s.back_steps
        if self.direction > 0:
            new = max(new, min(self.start, u))
        else:
            new = min(new, max(self.start, u))
        if new != u:
            self.res.set_voltage(new)
            self.log(f"Very Bad: назад -> {new:.2f} кВ")
        else:
            self.log("Very Bad: уже на Start, ждём")
