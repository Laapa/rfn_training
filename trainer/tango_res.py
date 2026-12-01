"""Настоящий резонатор через Tango. Снаружи выглядит так же, как EpicsResonator.

Устройства одного резонатора: <prefix>/mod, <prefix>/cav, <prefix>/sspa  (prefix, например, rf2/1e2)
    mod : ModSt, ModU, ModI (bool) - Готовность, АРУ U, АРУ I
          Ucav, Ifid (ro)          - измеренные U резонатора (кВ) и I фидера (А)
          UcavSetpoint, IfidSetpoint (rw) - уставки
          команды ModOn(), ModOff(), RstAll()
    cav : Vac (ro)                 - вакуум
    sspa: SspaPforw, SspaPrefl (ro) - падающая и отражённая мощность, кВт
"""
import tango


class TangoResonator:
    def __init__(self, prefix="", vac_coeff=1500.0, vac_is_current=False, timeout_ms=1000,
                 devices=None):
        """devices - явные адреса {"mod": ..., "cav": ..., "sspa": ...} (для тестов);
        обычно не нужен: адреса строятся из prefix."""
        devices = devices or {d: f"{prefix}/{d}" for d in ("mod", "cav", "sspa")}
        self.devices = devices
        self.vac_coeff = vac_coeff
        self.vac_is_current = vac_is_current    # True, если Vac отдаёт ток насоса (А), а не Торр
        self.timeout_ms = timeout_ms
        self.proxies = {}                       # подключаемся при первом обращении (см. _call)
        self.read_only = False                  # «Только просмотр»: запись и команды - ошибка
        self.connected = True

    def _call(self, dev, method, *args):
        """Любое обращение к Tango: _call("mod", "read_attribute", "Ucav").
        Подключение к устройству - здесь же, при первой надобности: если стенд (или база Tango)
        недоступен при запуске, программа всё равно откроется и будет пробовать снова каждый тик.
        Запоминаем, есть ли связь (для лампы «Авария» и сообщений)."""
        if self.read_only and method in ("write_attribute", "command_inout"):
            raise IOError("только просмотр: запись в стенд запрещена")
        try:
            proxy = self.proxies.get(dev)
            if proxy is None:
                proxy = tango.DeviceProxy(self.devices[dev])
                proxy.set_timeout_millis(self.timeout_ms)   # зависшее устройство не вешает программу надолго
                self.proxies[dev] = proxy
            result = getattr(proxy, method)(*args)
            self.connected = True
            return result
        except tango.DevFailed as e:
            self.connected = False
            text = e.args[0].desc.strip().splitlines()[0] if e.args else str(e)   # первая строка
            raise IOError(text) from None

    def _read(self, dev, *attrs):
        """Прочитать атрибуты и отдать значения - только если им можно верить. Качество INVALID
        (датчик выключен/сломан) -> IOError: для алгоритма это «нет связи», а не «вакуум 0 = идеальный»."""
        values = []
        for a in self._call(dev, "read_attributes", list(attrs)):
            if a.quality == tango.AttrQuality.ATTR_INVALID or a.value is None:
                raise IOError(f"{self.devices[dev]}/{a.name} недостоверен (INVALID): датчик выключен или неисправен")
            values.append(a.value)
        return values if len(values) > 1 else values[0]

    def model(self, dev, attr=None):
        """Полное имя устройства/атрибута для Taurus: model("mod", "Ucav") -> rf2/1e2/mod/Ucav."""
        name = self.devices[dev]
        return f"{name}/{attr}" if attr else name

    # --- то, чем пользуется алгоритм
    def read_vacuum(self):
        """Вакуум в Торр."""
        v = self._read("cav", "Vac")
        return v / self.vac_coeff if self.vac_is_current else v

    def read_ready(self):
        """«Готовность» модулятора (mod/ModSt)."""
        return self._read("mod", "ModSt")

    def read_setpoint(self):
        return self._read("mod", "UcavSetpoint")

    def set_voltage(self, kv):
        self._call("mod", "write_attribute", "UcavSetpoint", float(kv))

    def read_current(self):
        return self._read("mod", "IfidSetpoint")

    def set_current(self, a):
        self._call("mod", "write_attribute", "IfidSetpoint", float(a))

    # --- то, что показывает окно
    def read_measurements(self):
        st, au, ai, u, i = self._read("mod", "ModSt", "ModU", "ModI", "Ucav", "Ifid")
        p_fwd, p_ref = self._read("sspa", "SspaPforw", "SspaPrefl")
        vac = self.read_vacuum()
        state = self._call("mod", "state")
        return {
            "rf_on": state == tango.DevState.ON,                               # лампа «Вкл»
            "fault": state in (tango.DevState.FAULT, tango.DevState.ALARM),     # для лампы «Авария»
            "u": u, "i": i, "p_fwd": p_fwd, "p_ref": p_ref,
            "pump_a": vac * self.vac_coeff,       # ток насоса, А
            "ready": st, "agc_u": au, "agc_i": ai,
        }

    # --- кнопки
    def reset_all(self):
        self._call("mod", "command_inout", "RstAll")

    def mod_on(self):
        self._call("mod", "command_inout", "ModOn")

    def mod_off(self):
        self._call("mod", "command_inout", "ModOff")
