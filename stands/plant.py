"""«Физика» фейкового резонатора - общая для фейкового Tango и фейкового EPICS.

Снаружи у стендов ровно те адреса и атрибуты, что программа знает сейчас, ничего лишнего.
Всё «живое» - здесь, внутри:

  напряжение   Ucav плавно догоняет уставку (~1 с), чуть шумит; ВЧ выключено - падает к 0
  вакуум       базовый ~8e-10 Торр (это Good), но у каждого резонатора есть «грязные» места -
               напряжения, где вакуум резко хуже (выше Very Bad 1e-8). Если стоять рядом с таким
               местом, оно понемногу «тренируется» и становится чище - как в жизни.
  авария       вакуум хуже 6e-8 (например, быстро проскочили грязное место без тренировки) ->
               блокировка: ВЧ выключается, State = FAULT, «Готовности» нет. Сброс (RstAll),
               потом Вкл (ModOn) - снова работает.
  мощности     Pпад ~ U^2, Pотр - несколько процентов от неё.

Числа подобраны так, чтобы сценарии шли минутами, а не часами. Время можно ускорить: speed.
"""
import math
import random
import threading
import time

BASE_VAC = 8e-10          # чистый резонатор, Торр (порог Good в программе по умолчанию 2e-9)
FAULT_VAC = 6e-8          # хуже этого - блокировка
TRAIN_RATE = 1 / 60.0     # как быстро «тренируется» грязное место, если стоять на нём (1/с)
MIN_STRENGTH = 0.3        # совсем дочиста не тренируется

# грязные места: (центр, кВ; ширина, кВ; сила). Сила 25 -> вакуум в 26 раз хуже базового (~2e-8)
SPOTS = {
    0: [(9.5, 0.6, 25.0), (18.5, 0.8, 15.0), (23.0, 0.5, 120.0)],
    1: [(7.0, 0.5, 20.0), (14.0, 0.7, 30.0), (21.5, 0.6, 60.0)],
    2: [(11.0, 0.6, 35.0), (16.5, 0.5, 12.0), (24.0, 0.7, 150.0)],
}


class Plant:
    def __init__(self, index=0, u_set=5.0, i_set=1.0, rf_on=True, seed=None):
        self.rnd = random.Random(seed if seed is not None else index)
        self.spots = [list(s) for s in SPOTS[index % len(SPOTS)]]
        self.lock = threading.Lock()
        self.u_set, self.i_set = u_set, i_set
        self.u = u_set if rf_on else 0.0
        self.rf_on = rf_on
        self.fault = False
        self.vac = BASE_VAC
        self.p_fwd = self.p_ref = 0.0
        self.i = 0.0

    # --- то, что можно сделать с резонатором снаружи (команды и запись уставок)
    def mod_on(self):
        with self.lock:
            if not self.fault:          # пока блокировка не сброшена - не включается
                self.rf_on = True

    def mod_off(self):
        with self.lock:
            self.rf_on = False

    def reset_all(self):
        with self.lock:
            self.fault = False          # ВЧ остаётся выключенным: включать - отдельно, кнопкой Вкл

    def set_u(self, kv):
        with self.lock:
            self.u_set = max(0.0, float(kv))

    def set_i(self, a):
        with self.lock:
            self.i_set = max(0.0, float(a))

    @property
    def ready(self):
        return self.rf_on and not self.fault

    # --- один шаг времени
    def step(self, dt):
        with self.lock:
            target = self.u_set if self.ready else 0.0
            self.u += (target - self.u) * (1 - math.exp(-dt / (1.0 if self.ready else 0.5)))
            self.u = max(0.0, self.u + self.rnd.gauss(0, 0.005))

            dirt = 0.0
            for spot in self.spots:                     # грязные места рядом с текущим U
                center, width, strength = spot
                near = math.exp(-((self.u - center) / width) ** 2) if self.u > 0.5 else 0.0
                dirt += strength * near
                if self.ready:                          # стоим рядом - тренируется (чем ближе, тем быстрее)
                    spot[2] = MIN_STRENGTH + (strength - MIN_STRENGTH) * math.exp(-dt * TRAIN_RATE * near)
            target_vac = BASE_VAC * (1 + dirt) * math.exp(self.rnd.gauss(0, 0.04))
            self.vac += (target_vac - self.vac) * (1 - math.exp(-dt / 1.5))     # насос не мгновенный

            if self.vac > FAULT_VAC and not self.fault:
                self.fault, self.rf_on = True, False

            on = 1.0 if self.ready else 0.0
            self.i = on * self.i_set + self.rnd.gauss(0, 0.005) * on
            self.p_fwd = on * 0.02 * self.u ** 2 * (1 + self.rnd.gauss(0, 0.01))
            self.p_ref = self.p_fwd * (0.03 + 0.02 * min(dirt, 10) / 10) * on

    def state(self):
        return "FAULT" if self.fault else ("ON" if self.rf_on else "OFF")


def run_forever(plants, speed=1.0, period=0.1, before_step=None):
    """Крутить физику всех резонаторов в фоне. before_step(dt) - например, «оператор» у EPICS."""
    def loop():
        last = time.monotonic()
        while True:
            time.sleep(period)
            now = time.monotonic()
            dt, last = (now - last) * speed, now
            if before_step:
                before_step(dt)
            for p in plants:
                p.step(dt)
    threading.Thread(target=loop, daemon=True, name="plant").start()
