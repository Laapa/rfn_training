import threading

import epics
import epics.ca

CREATE_LOCK = threading.Lock()

INVALID = 3

DEVICE = {
    "ModSt": "MOD", "ModU": "MOD", "ModI": "MOD", "Ucav": "MOD", "Ifid": "MOD",
    "UcavSetpoint": "MOD", "IfidSetpoint": "MOD", "ModOn": "MOD", "ModOff": "MOD", "RstAll": "MOD",
    "RfOn": "MOD", "Fault": "MOD",
    "Vac": "CAV",
    "SspaPforw": "SSPA", "SspaPrefl": "SSPA",
}


def pv_names(prefix, overrides=None):
    names = {key: (f"{prefix}:{dev}:{key}" if prefix else None) for key, dev in DEVICE.items()}
    names.update(overrides or {})
    return names


class EpicsResonator:
    def __init__(self, prefix="", vac_coeff=1500.0, timeout_s=1.0, pv=None):
        self.names = pv_names(prefix, pv)
        self.vac_coeff = vac_coeff
        self.timeout = timeout_s
        self.pvs = {}
        self.connected = True
        self.read_only = False
        if epics.ca.libca is None:
            epics.ca.initialize_libca()

    def _pv(self, key):
        if key not in self.pvs:
            with CREATE_LOCK:
                epics.ca.use_initial_context()
                self.pvs[key] = epics.PV(self.names[key], auto_monitor=False, connection_timeout=self.timeout)
        return self.pvs[key]

    def _get(self, key):
        data = self._pv(key).get_with_metadata(timeout=self.timeout, use_monitor=False, form="time")
        if data is None or data.get("value") is None:
            self.connected = False
            raise IOError(f"нет ответа от PV {self.names[key]}")
        self.connected = True
        if data.get("severity") == INVALID:
            raise IOError(f"PV {self.names[key]} недостоверен (INVALID): датчик выключен или неисправен")
        return data["value"]

    def _put(self, key, value):
        if self.read_only:
            raise IOError("только просмотр: запись в стенд запрещена")
        pv = self._pv(key)
        if not pv.wait_for_connection(timeout=self.timeout) or pv.put(value, wait=True, timeout=self.timeout) is None:
            self.connected = False
            raise IOError(f"не записалось в PV {self.names[key]}")
        self.connected = True

    @property
    def can_train(self):
        return self._has("UcavSetpoint")

    def _has(self, key):
        return self.names.get(key) is not None

    def _opt(self, key, kind=float):
        return kind(self._get(key)) if self._has(key) else None

    def _need(self, key):
        if not self._has(key):
            raise IOError(f"для «{key}» не задан PV в настройках - на этом стенде так нельзя")

    def read_vacuum(self):
        return float(self._get("Vac"))

    def read_ready(self):
        return bool(self._get("ModSt")) if self._has("ModSt") else True

    def read_setpoint(self):
        return self._opt("UcavSetpoint")

    def set_voltage(self, kv):
        self._need("UcavSetpoint")
        self._put("UcavSetpoint", float(kv))

    def read_current(self):
        return self._opt("IfidSetpoint")

    def set_current(self, a):
        self._need("IfidSetpoint")
        self._put("IfidSetpoint", float(a))

    def read_measurements(self):
        ready = self._opt("ModSt", bool)
        vac = self.read_vacuum()
        return {
            "rf_on": self._opt("RfOn", bool) if self._has("RfOn") else ready,
            "fault": bool(self._opt("Fault", bool)),
            "u": self._opt("Ucav"), "i": self._opt("Ifid"),
            "p_fwd": self._opt("SspaPforw"), "p_ref": self._opt("SspaPrefl"),
            "pump_a": vac * self.vac_coeff,
            "ready": ready, "agc_u": self._opt("ModU", bool), "agc_i": self._opt("ModI", bool),
        }

    def reset_all(self):
        self._need("RstAll")
        self._put("RstAll", 1)

    def mod_on(self):
        self._need("ModOn")
        self._put("ModOn", 1)

    def mod_off(self):
        self._need("ModOff")
        self._put("ModOff", 1)
