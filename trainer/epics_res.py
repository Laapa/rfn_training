"""Резонатор через EPICS (Channel Access, библиотека pyepics). Снаружи - как TangoResonator.

В EPICS нет «устройств с атрибутами и командами», есть только PV (process variable) - переменные с именами.
Поэтому:
  - атрибут Tango  mod/Ucav        -> PV  <prefix>:MOD:Ucav
  - команда Tango  mod/ModOn()     -> запись 1 в PV  <prefix>:MOD:ModOn
  - State Tango (лампы Вкл/Авария) -> PV <prefix>:MOD:RfOn и <prefix>:MOD:Fault (0/1)

Настоящих имён PV стенда мы пока не знаем - поэтому имена по шаблону, а любое можно заменить в config:
    {"type": "epics", "prefix": "RF2", "pv": {"Ucav": "RF2:CAV:Voltage", "Fault": null}}
null - такой PV на стенде нет: RfOn берётся из «Готовности» (ModSt), Fault считается 0.

Где искать IOC - "epics_ca_addr_list" в config (EPICS_CA_ADDR_LIST), см. main.py.
"""
import threading

import epics
import epics.ca

# У каждого резонатора свой поток-работник (trainer/worker.py). Библиотека CA падает (программа молча
# закрывается), если несколько потоков одновременно впервые подключаются к EPICS. Поэтому:
#   - EPICS инициализируем один раз, в главном потоке, при создании первого резонатора;
#   - новые подключения к PV создаём по очереди (CREATE_LOCK). Чтение/запись уже подключённых - параллельно.
CREATE_LOCK = threading.Lock()

INVALID = 3   # severity INVALID_ALARM: IOC пометил значение как недостоверное

# какой PV в каком «устройстве» (средняя часть имени по шаблону)
DEVICE = {
    "ModSt": "MOD", "ModU": "MOD", "ModI": "MOD", "Ucav": "MOD", "Ifid": "MOD",
    "UcavSetpoint": "MOD", "IfidSetpoint": "MOD", "ModOn": "MOD", "ModOff": "MOD", "RstAll": "MOD",
    "RfOn": "MOD", "Fault": "MOD",
    "Vac": "CAV",
    "SspaPforw": "SSPA", "SspaPrefl": "SSPA",
}


def pv_names(prefix, overrides=None):
    """Полные имена PV: по шаблону <prefix>:<устройство>:<имя> + замены из config.
    Без prefix шаблона нет: есть только PV, перечисленные в "pv" (например, только Ucav и Vac -
    для просмотра графиков). Обязателен только вакуум; чего нет - в окне прочерк."""
    names = {key: (f"{prefix}:{dev}:{key}" if prefix else None) for key, dev in DEVICE.items()}
    names.update(overrides or {})
    return names


class EpicsResonator:
    def __init__(self, prefix="", vac_coeff=1500.0, timeout_s=1.0, pv=None):
        self.names = pv_names(prefix, pv)
        self.vac_coeff = vac_coeff              # только для колонки «ток насоса» в .dat (как в старой программе)
        self.timeout = timeout_s
        self.pvs = {}                           # подключаемся при первом обращении (как в TangoResonator)
        self.connected = True
        self.read_only = False                  # «Только просмотр»: любая запись в стенд - ошибка
        if epics.ca.libca is None:              # один раз на программу (повторный вызов пересоздал бы контекст)
            epics.ca.initialize_libca()         # в главном потоке, до запуска работников

    def _pv(self, key):
        if key not in self.pvs:
            with CREATE_LOCK:                   # по очереди, см. CREATE_LOCK
                epics.ca.use_initial_context()  # этот поток - в общий контекст EPICS главного потока
                # auto_monitor=False: читаем свежее значение каждый раз (как в Tango), без подписки
                self.pvs[key] = epics.PV(self.names[key], auto_monitor=False, connection_timeout=self.timeout)
        return self.pvs[key]

    def _get(self, key):
        """Прочитать PV вместе с пометкой тревоги (severity). Число отдаём, только если ему можно верить:
          - нет ответа: pyepics молча отдаёт None -> IOError (иначе алгоритм получил бы None вместо вакуума);
          - severity INVALID: IOC сам говорит «не верь этому числу» (датчик выключен/сломан, а значение
            при этом может быть 0 = «идеальный вакуум»!) -> IOError. Для алгоритма это «нет связи»:
            AUTO выключится, загорится «Авария». MINOR/MAJOR - обычные тревоги, число настоящее."""
        data = self._pv(key).get_with_metadata(timeout=self.timeout, use_monitor=False, form="time")
        if data is None or data.get("value") is None:
            self.connected = False
            raise IOError(f"нет ответа от PV {self.names[key]}")
        self.connected = True
        if data.get("severity") == INVALID:
            raise IOError(f"PV {self.names[key]} недостоверен (INVALID): датчик выключен или неисправен")
        return data["value"]

    def _put(self, key, value):
        """Записать в PV и дождаться подтверждения от IOC."""
        if self.read_only:
            raise IOError("только просмотр: запись в стенд запрещена")
        pv = self._pv(key)
        if not pv.wait_for_connection(timeout=self.timeout) or pv.put(value, wait=True, timeout=self.timeout) is None:
            self.connected = False
            raise IOError(f"не записалось в PV {self.names[key]}")
        self.connected = True

    @property
    def can_train(self):
        """Можно ли тренировать: без PV уставки напряжения автомату нечем двигать - только просмотр."""
        return self._has("UcavSetpoint")

    def _has(self, key):
        return self.names.get(key) is not None

    def _opt(self, key, kind=float):
        """Необязательная величина: нет такого PV на стенде - None (в окне прочерк)."""
        return kind(self._get(key)) if self._has(key) else None

    def _need(self, key):
        """Для записи PV обязателен: нет - понятная ошибка (например, уставка в режиме «только графики»)."""
        if not self._has(key):
            raise IOError(f"для «{key}» не задан PV в настройках - на этом стенде так нельзя")

    # --- то, чем пользуется алгоритм
    def read_vacuum(self):
        """Вакуум в Торр."""
        return float(self._get("Vac"))

    def read_ready(self):
        """«Готовность» модулятора (ModSt). Нет такого PV - считаем готовым (сигнала просто нет)."""
        return bool(self._get("ModSt")) if self._has("ModSt") else True

    def read_setpoint(self):
        """Уставка U; нет PV уставки - None."""
        return self._opt("UcavSetpoint")

    def set_voltage(self, kv):
        self._need("UcavSetpoint")
        self._put("UcavSetpoint", float(kv))

    def read_current(self):
        return self._opt("IfidSetpoint")

    def set_current(self, a):
        self._need("IfidSetpoint")
        self._put("IfidSetpoint", float(a))

    # --- то, что показывает окно
    def read_measurements(self):
        """Всё для окна. Чего нет на стенде (PV не задан) - None, в окне прочерк."""
        ready = self._opt("ModSt", bool)
        vac = self.read_vacuum()
        return {
            "rf_on": self._opt("RfOn", bool) if self._has("RfOn") else ready,   # лампа «Вкл»
            "fault": bool(self._opt("Fault", bool)),                            # для лампы «Авария»
            "u": self._opt("Ucav"), "i": self._opt("Ifid"),
            "p_fwd": self._opt("SspaPforw"), "p_ref": self._opt("SspaPrefl"),
            "pump_a": vac * self.vac_coeff,       # ток насоса, А (колонка .dat)
            "ready": ready, "agc_u": self._opt("ModU", bool), "agc_i": self._opt("ModI", bool),
        }

    # --- кнопки: команда = записать 1 в PV
    def reset_all(self):
        self._need("RstAll")
        self._put("RstAll", 1)

    def mod_on(self):
        self._need("ModOn")
        self._put("ModOn", 1)

    def mod_off(self):
        self._need("ModOff")
        self._put("ModOff", 1)
