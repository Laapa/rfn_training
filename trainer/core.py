"""Алгоритм автоматической тренировки одного резонатора.

Не зависит ни от Qt, ни от Tango. Работает с любым объектом, у которого есть:
    read_vacuum()   -> вакуум (чем больше число, тем хуже)
    read_setpoint() -> текущая уставка напряжения, кВ
    set_voltage(kv) -> выставить уставку, кВ
tick(now) нужно вызывать примерно раз в секунду (now - время в секундах).

Зоны (галка «Тренировать только в зонах» в окне «Зоны»): вместо одного диапазона Low..High -
несколько участков, например 9-10, 18-19, 42-43 кВ. Внутри зоны - обычная тренировка (шаг dU,
ждём Good, dt). Между зонами - быстрый линейный переход (transit_step кВ за тик) БЕЗ контроля
вакуума: резонатор уже тренирован, и где у него плохо, мы знаем - это и есть зоны.
Работает во всех методах: Start/Stop - начало первой зоны и конец последней.
"""
import math
from dataclasses import dataclass, field

UP, DOWN, ZONE = "Processing UP", "Processing DOWN", "ZONE"
SAW = "SAW (пила)"   # плавно Low -> High, резко в Low, снова вверх
EPS = 1e-3           # допуск сравнения уставки со Stop, кВ (1 В): устройство может вернуть 24.999998 вместо 25

# Состояния автомата
MANUAL = "MANUAL"        # тренировка выключена
WAIT_GOOD = "WAIT_GOOD"  # ждём, пока вакуум станет Good
DELAY = "DELAY"          # вакуум Good, отсчитываем Response Delay
BACKOFF = "BACKOFF"      # был Very Bad: отступили назад, ждём Good или Timeout
TRANSIT = "TRANSIT"      # зоны: быстро едем к началу следующей зоны, вакуум не смотрим


@dataclass
class Settings:
    low: float = 5.0              # нижнее напряжение тренировки (поле Low), кВ
    high: float = 25.0            # верхнее напряжение тренировки (поле High), кВ
    step: float = 0.5             # шаг изменения уставки (поле Step), кВ
    sequence: str = UP
    response_delay: float = 10.0  # с
    timeout: float = 30.0         # с
    good: float = 2e-9
    bad: float = 5e-9
    very_bad: float = 1e-8
    back_steps: int = 3
    # Верхнего предела U нет: установки разные, сколько можно - знает тот, кто ставит Umax
    use_zones: bool = False       # тренировать только в зонах
    zones: list = field(default_factory=list)   # [[от, до], ...], кВ
    transit_step: float = 2.0     # переход между зонами: кВ за тик (тик ~1 с), вакуум не смотрим

    def zone_list(self):
        """Включённые зоны по возрастанию: [(от, до), ...]. Зоны выключены - пустой список."""
        if not self.use_zones:
            return []
        return sorted((float(lo), float(hi)) for lo, hi in self.zones)

    def bounds(self):
        """Где тренируем: (Low, High) - или от начала первой зоны до конца последней."""
        z = self.zone_list()
        return (z[0][0], z[-1][1]) if z else (self.low, self.high)

    def check(self):
        """Пустая строка, если настройки в порядке, иначе текст ошибки."""
        if self.sequence not in (UP, DOWN, ZONE, SAW):
            return f"Неизвестный метод {self.sequence}"
        if self.step <= 0:
            return "Step должен быть больше 0"
        if self.low >= self.high:
            return "Low должен быть меньше High"
        if self.low < 0:
            return "Low не может быть меньше 0"
        if not 0 < self.good < self.bad < self.very_bad:
            return "Нужно 0 < Good < Bad < Very Bad"
        if self.use_zones:
            return self.check_zones()
        return ""

    def check_zones(self):
        try:
            zones = self.zone_list()
        except (TypeError, ValueError):
            return "Зоны записаны неправильно"
        if not zones:
            return "Зоны включены, но ни одной не задано"
        if self.transit_step <= 0:
            return "Шаг перехода между зонами должен быть больше 0"
        prev = None
        for lo, hi in zones:
            if lo < 0:
                return f"Зона {lo:g}-{hi:g}: напряжение не может быть меньше 0"
            if lo >= hi:
                return f"Зона {lo:g}-{hi:g}: начало должно быть меньше конца"
            if prev is not None and lo <= prev + EPS:
                return f"Зоны пересекаются или стыкуются у {lo:g} кВ - объедините их в одну"
            prev = hi
        return ""


class Trainer:
    def __init__(self, resonator, settings, log=print):
        self.res = resonator
        self.s = settings
        self.log = log
        self.state = MANUAL
        self.direction = +1     # +1 вверх, -1 вниз
        self.pass_no = 0        # номер прохода: +1 при запуске AUTO и сбросе пилы (для цветов на графике V(U))
        self.t_mark = 0.0       # когда начали отсчёт Response Delay / Timeout
        self.finished = False   # дошли до Stop (повод для фанфар)
        self.vacuum = 0.0       # последнее прочитанное значение (для экрана)
        self.paused = False     # кнопка Stop/Start: шаги вперёд на паузе, защита работает
        self.not_ready = False  # нет «Готовности» (ВЧ выключено/блокировка) - автомат стоит
        self.error = ""         # почему автомат сам вышел из AUTO (ошибка связи) - для лампы «Авария»
        self.transit_to = None  # зоны: куда едем в TRANSIT (начало следующей зоны), кВ

    # Start и Stop не вводятся, а вычисляются из Low/High (или зон) и направления
    @property
    def start(self):
        low, high = self.s.bounds()
        return low if self.direction > 0 else high

    @property
    def stop(self):
        low, high = self.s.bounds()
        return high if self.direction > 0 else low

    def enable(self, now):
        """Поставили галку AUTO. Возвращает False, если начать нельзя."""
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
        self.pass_no += 1
        self.state = WAIT_GOOD
        self.log(f"AUTO: {s.sequence}, Start {self.start:g} кВ, Stop {self.stop:g} кВ"
                 + (f", зон: {len(s.zone_list())}" if s.use_zones else ""))
        if s.use_zones and self.zone_at(u) is None:     # стоим между зонами - сразу едем к ближайшей впереди
            target = self.next_zone_start(u)
            if target is not None:
                self._start_transit(target)
        return True

    def disable(self):
        """Сняли галку (или программа сама сняла)."""
        self.state = MANUAL
        self.transit_to = None
        self.log("MANUAL")

    def tick(self, now):
        """Один шаг алгоритма. Любая ошибка связи с устройством -> MANUAL, напряжение не трогаем."""
        try:
            self._tick(now)
        except Exception as e:
            if self.state != MANUAL:
                self.error = f"Ошибка связи: {e}"
                self.log(f"{self.error}. Тренировка остановлена")
                self.disable()

    def _tick(self, now):
        vac = self.res.read_vacuum()   # вакуум читаем всегда, даже в MANUAL
        self.vacuum = vac
        if self.state == MANUAL:
            return
        s = self.s

        # Very Bad в любой момент -> сразу 3 шага назад (кроме перехода между зонами: там вакуум не смотрим)
        if vac >= s.very_bad and self.state not in (BACKOFF, TRANSIT):
            self._step_back()
            self.state = BACKOFF
            self.t_mark = now
            return

        # Нет «Готовности» (ВЧ выключено, сработала блокировка) - ничего не трогаем и ждём.
        # Иначе уставка уползла бы вверх, а после включения ВЧ напряжение прыгнуло бы на неё.
        if not self.ready():
            if not self.not_ready:
                self.log("Нет готовности (ВЧ выключено) - автомат ждёт")
                self.not_ready = True
            return
        if self.not_ready:
            self.not_ready = False
            if self.state == TRANSIT:
                self.log("Готовность есть - продолжаем переход к зоне")
            else:
                self.log("Готовность есть - автомат продолжает (снова ждём Good)")
                self.state = WAIT_GOOD

        # Переход между зонами: каждый тик - шаг transit_step, вакуум не смотрим. Stop (пауза) - стоим
        if self.state == TRANSIT:
            if not self.paused:
                self._transit_step()
            return

        # После отступа: стал Good -> идём дальше вперёд,
        # за Timeout так и не стал Good -> ещё 3 шага назад (вплоть до Start)
        if self.state == BACKOFF:
            if vac <= s.good:
                self.state = DELAY
                self.t_mark = now
            elif now - self.t_mark >= s.timeout:
                self._step_back()
                self.t_mark = now
            return

        if self.state == WAIT_GOOD:  # ждём именно Good
            if vac <= s.good:
                self.state = DELAY
                self.t_mark = now
            return

        # DELAY: отсчитываем Response Delay; если стало Bad - отсчёт сначала
        if vac >= s.bad:
            self.state = WAIT_GOOD
        elif now - self.t_mark >= s.response_delay and not self.paused:
            self._step_forward()

    def ready(self):
        """Готов ли модулятор (лампочка «Готовность»). Если резонатор этого не умеет - считаем, что готов."""
        read_ready = getattr(self.res, "read_ready", None)
        return read_ready() if read_ready else True

    def set_paused(self, paused):
        """Кнопки Stop / Start: остановить шаги вперёд, не выходя из AUTO.
        Откат при Very Bad на паузе продолжает работать - это защита."""
        self.paused = paused
        self.log("Пауза" if paused else "Продолжаем")

    def set_sequence(self, seq):
        """Сменить метод (можно на ходу). Направление - сразу, чтобы отступ при Very Bad
        и стрелка ▲/▼ не жили по старому методу до следующего шага."""
        self.s.sequence = seq
        self._cancel_transit()
        if seq in (UP, SAW):
            self.direction = +1
        elif seq == DOWN:
            self.direction = -1
        # ZONE: едем туда же, куда ехали

    def reverse(self):
        """Кнопка Reverse: развернуть направление."""
        s = self.s
        if s.sequence == UP:
            self.set_sequence(DOWN)
        elif s.sequence == DOWN:
            self.set_sequence(UP)
        elif s.sequence == ZONE:
            self._cancel_transit()
            self.direction = -self.direction
        else:
            self.log("В режиме SAW разворота нет")
            return
        self.log(f"Reverse: теперь Stop {self.stop:g} кВ")

    # ---------------------------------------------------------------------

    def at_or_past_stop(self, u):
        """Уставка u уже на Stop или за ним (с допуском EPS)."""
        return (u - self.stop) * self.direction >= -EPS

    def sync_direction(self, u):
        if self.s.sequence in (UP, SAW):
            self.direction = +1
        elif self.s.sequence == DOWN:
            self.direction = -1
        elif self.state == MANUAL:  # ZONE при запуске: едем туда, где есть куда ехать
            self.direction = +1 if u < self.s.bounds()[1] else -1

    # --- зоны

    def zone_at(self, u):
        """Зона (от, до), в которой стоит уставка u, или None - между зонами (или зоны выключены)."""
        for lo, hi in self.s.zone_list():
            if lo - EPS <= u <= hi + EPS:
                return lo, hi
        return None

    def next_zone_start(self, u):
        """Начало ближайшей зоны впереди по направлению (вверх - её «от», вниз - её «до»), или None."""
        zones = self.s.zone_list()
        if self.direction > 0:
            return next((lo for lo, hi in zones if lo > u + EPS), None)
        return next((hi for lo, hi in reversed(zones) if hi < u - EPS), None)

    def _start_transit(self, target):
        self.state = TRANSIT
        self.transit_to = target
        self.log(f"Переход к зоне -> {target:g} кВ (по {self.s.transit_step:g} кВ за тик, вакуум не смотрим)")

    def _transit_step(self):
        """Один шаг перехода: линейно, transit_step кВ за тик, последний шаг - ровно на начало зоны."""
        u = self.res.read_setpoint()
        target = self.transit_to
        if abs(target - u) <= self.s.transit_step + EPS:
            new = target
        else:
            new = u + math.copysign(self.s.transit_step, target - u)
        self.res.set_voltage(new)
        if new == target:
            self.state = WAIT_GOOD
            self.transit_to = None
            self.log(f"Зона с {target:g} кВ: тренируем (ждём Good)")

    def _cancel_transit(self):
        """Метод или направление поменяли посреди перехода: следующий шаг сам решит, куда ехать."""
        if self.state == TRANSIT:
            self.state = WAIT_GOOD
            self.transit_to = None

    # --- шаги

    def _step_forward(self):
        u = self.res.read_setpoint()
        self.sync_direction(u)      # Sequence могли поменять на ходу
        self.state = WAIT_GOOD
        if not self.at_or_past_stop(u):            # до Stop ещё не дошли - шаг
            edge = self.stop
            if self.s.use_zones:
                zone = self.zone_at(u)
                if zone is not None:
                    edge = zone[1] if self.direction > 0 else zone[0]   # конец этой зоны по направлению
                if zone is None or (edge - u) * self.direction <= EPS:  # между зонами или зона пройдена
                    target = self.next_zone_start(u)
                    if target is not None:
                        self._start_transit(target)
                        return
                    edge = self.stop
            u = u + self.direction * self.s.step
            if (u - edge) * self.direction > 0:
                u = edge            # не перескакиваем конец зоны / Stop
            self.res.set_voltage(u)
            self.log(f"Шаг -> {u:.2f} кВ")
            if self.s.sequence == SAW:
                return              # на High стоим одну выдержку, сброс - следующим шагом
        if self.at_or_past_stop(u):                # на Stop (или Low/High поменяли на ходу)
            self._at_stop()

    def _at_stop(self):
        if self.s.sequence == ZONE:
            self.direction = -self.direction       # разворот на краю
            self.log(f"ZONE: разворот, теперь Stop {self.stop} кВ")
        elif self.s.sequence == SAW:
            self.res.set_voltage(self.start)       # резко вниз, дальше снова вверх
            self.pass_no += 1
            self.log(f"Пила: сброс -> {self.start:g} кВ")
        else:
            self.finished = True                   # дошли - фанфары и MANUAL
            self.log("Дошли до Stop")
            self.disable()

    def _step_back(self):
        u = self.res.read_setpoint()
        new = u - self.direction * self.s.step * self.s.back_steps
        # дальше Start (в зонах - дальше начала своей зоны) не отступаем; если уже за ним - стоим на месте
        limit = self.start
        zone = self.zone_at(u) if self.s.use_zones else None
        if zone is not None:
            limit = zone[0] if self.direction > 0 else zone[1]
        if self.direction > 0:
            new = max(new, min(limit, u))
        else:
            new = min(new, max(limit, u))
        if new != u:
            self.res.set_voltage(new)
            self.log(f"Very Bad: назад -> {new:.2f} кВ")
        else:
            self.log("Very Bad: уже на начале " + ("зоны" if zone else "(Start)") + ", ждём")
