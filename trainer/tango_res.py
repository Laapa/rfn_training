import tango


class TangoResonator:
    def __init__(self, prefix="", vac_coeff=1500.0, timeout_ms=1000,
                 devices=None):
        devices = devices or {d: f"{prefix}/{d}" for d in ("mod", "cav", "sspa")}
        self.devices = devices
        self.vac_coeff = vac_coeff
        self.timeout_ms = timeout_ms
        self.proxies = {}
        self.read_only = False
        self.connected = True

    can_train = True

    def _call(self, dev, method, *args):
        if self.read_only and method in ("write_attribute", "command_inout"):
            raise IOError("только просмотр: запись в стенд запрещена")
        try:
            proxy = self.proxies.get(dev)
            if proxy is None:
                proxy = tango.DeviceProxy(self.devices[dev])
                proxy.set_timeout_millis(self.timeout_ms)
                self.proxies[dev] = proxy
            result = getattr(proxy, method)(*args)
            self.connected = True
            return result
        except tango.DevFailed as e:
            self.connected = False
            text = e.args[0].desc.strip().splitlines()[0] if e.args else str(e)
            raise IOError(text) from None

    def _read(self, dev, *attrs):
        values = []
        for a in self._call(dev, "read_attributes", list(attrs)):
            if a.quality == tango.AttrQuality.ATTR_INVALID or a.value is None:
                raise IOError(f"{self.devices[dev]}/{a.name} недостоверен (INVALID): датчик выключен или неисправен")
            values.append(a.value)
        return values if len(values) > 1 else values[0]

    def model(self, dev, attr=None):
        name = self.devices[dev]
        return f"{name}/{attr}" if attr else name

    def read_vacuum(self):
        return self._read("cav", "Vac")

    def read_ready(self):
        return self._read("mod", "ModSt")

    def read_setpoint(self):
        return self._read("mod", "UcavSetpoint")

    def set_voltage(self, kv):
        self._call("mod", "write_attribute", "UcavSetpoint", float(kv))

    def read_current(self):
        return self._read("mod", "IfidSetpoint")

    def set_current(self, a):
        self._call("mod", "write_attribute", "IfidSetpoint", float(a))

    def read_measurements(self):
        st, au, ai, u, i = self._read("mod", "ModSt", "ModU", "ModI", "Ucav", "Ifid")
        p_fwd, p_ref = self._read("sspa", "SspaPforw", "SspaPrefl")
        vac = self.read_vacuum()
        state = self._call("mod", "state")
        return {
            "rf_on": state == tango.DevState.ON,
            "fault": state in (tango.DevState.FAULT, tango.DevState.ALARM),
            "u": u, "i": i, "p_fwd": p_fwd, "p_ref": p_ref,
            "pump_a": vac * self.vac_coeff,
            "ready": st, "agc_u": au, "agc_i": ai,
        }

    def reset_all(self):
        self._call("mod", "command_inout", "RstAll")

    def mod_on(self):
        self._call("mod", "command_inout", "ModOn")

    def mod_off(self):
        self._call("mod", "command_inout", "ModOff")
