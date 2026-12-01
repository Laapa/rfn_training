"""Проверка TangoResonator на настоящих (тестовых) Tango device-серверах с теми же
именами атрибутов и команд, что на стенде. Нужен только PyTango, база Tango не нужна.
Запуск:  python -m tests.test_tango
(переписывать не обязательно)"""
import time

from tango import AttrWriteType, AttrQuality
from tango.server import Device, attribute, command
from tango.test_context import MultiDeviceTestContext

from trainer.core import Trainer, Settings, MANUAL
from trainer.tango_res import TangoResonator


class Mod(Device):
    ModSt = attribute(dtype=bool, fget=lambda self: self.on)
    ModU = attribute(dtype=bool, fget=lambda self: True)
    ModI = attribute(dtype=bool, fget=lambda self: False)
    Ucav = attribute(dtype=float, fget=lambda self: self.u if self.on else 0.0)
    Ifid = attribute(dtype=float, fget=lambda self: self.i)
    UcavSetpoint = attribute(dtype=float, access=AttrWriteType.READ_WRITE,
                             fget=lambda self: self.u, fset=lambda self, v: setattr(self, "u", v))
    IfidSetpoint = attribute(dtype=float, access=AttrWriteType.READ_WRITE,
                             fget=lambda self: self.i, fset=lambda self, v: setattr(self, "i", v))

    def init_device(self):
        super().init_device()
        self.u, self.i, self.on = 10.0, 0.0, True

    @command
    def ModOn(self):
        self.on = True

    @command
    def ModOff(self):
        self.on = False

    @command
    def RstAll(self):
        pass


class Cav(Device):
    gauge_off = False
    Vac = attribute(dtype=float,
                    fget=lambda self: (0.0, time.time(), AttrQuality.ATTR_INVALID) if Cav.gauge_off else 1e-9)

    @command(dtype_in=bool)
    def GaugeOff(self, off):
        Cav.gauge_off = off


class Sspa(Device):
    SspaPforw = attribute(dtype=float, fget=lambda self: 0.5)
    SspaPrefl = attribute(dtype=float, fget=lambda self: 0.1)


DEVICES = [{"class": Mod, "devices": [{"name": "rf2/1e2/mod"}]},
           {"class": Cav, "devices": [{"name": "rf2/1e2/cav"}]},
           {"class": Sspa, "devices": [{"name": "rf2/1e2/sspa"}]}]


def main():
    with MultiDeviceTestContext(DEVICES, process=True) as ctx:
        res = TangoResonator(devices={d: ctx.get_device_access(f"rf2/1e2/{d}") for d in ("mod", "cav", "sspa")})
        m = res.read_measurements()
        assert m["ready"] and m["agc_u"] and not m["agc_i"] and m["u"] == 10.0, m
        assert m["p_fwd"] == 0.5 and m["p_ref"] == 0.1
        print("ok чтение атрибутов:", m)

        res.set_current(2.5)
        assert res.read_current() == 2.5
        res.mod_off()
        assert not res.read_measurements()["ready"]
        res.mod_on()
        res.reset_all()
        print("ok запись уставок и команды ModOn/ModOff/RstAll")

        tr = Trainer(res, Settings(low=10, high=12, step=0.5, response_delay=2), log=print)
        assert tr.enable(0)
        for t in range(40):
            tr.tick(t)
        assert res.read_setpoint() == 12 and tr.finished
        print("ok тренировка 10 -> 12 кВ через Tango")

        # датчик вакуума выключен: 0 с качеством INVALID -> не вакуум, а ошибка -> MANUAL
        tr2 = Trainer(res, Settings(low=10, high=20, step=0.5, response_delay=0), log=print)
        res.set_voltage(10.0)
        assert tr2.enable(50)
        res._call("cav", "command_inout", "GaugeOff", True)
        for t in range(51, 55):
            tr2.tick(t)
        assert tr2.state == MANUAL and "INVALID" in tr2.error and res.read_setpoint() == 10.0, tr2.error
        res._call("cav", "command_inout", "GaugeOff", False)
        assert res.read_vacuum() == 1e-9
        print("ok датчик вакуума выключен (INVALID) -> MANUAL, уставку не тронули")

        # «Только просмотр»: читать можно, запись и команды - ошибка
        res.read_only = True
        for action in (lambda: res.set_voltage(15.0), res.mod_off):
            try:
                action()
                raise AssertionError("в режиме просмотра запись должна быть запрещена")
            except IOError as e:
                assert "только просмотр" in str(e)
        assert res.read_setpoint() == 10.0 and res.read_ready()
        res.read_only = False
        print("ok только просмотр: чтение работает, запись запрещена")

        res.set_voltage(11.0)
        tr.s.high = 20
        assert tr.enable(100)
    # контекст закрыт - device-серверов больше нет
    tr.tick(101)
    assert tr.state == MANUAL and not res.connected
    print("ok обрыв связи -> MANUAL")

    # стенда нет совсем: создать резонатор можно (программа откроется), чтение - понятная ошибка
    dead = TangoResonator(devices={d: f"tango://127.0.0.1:1/rf9/1e9/{d}#dbase=no" for d in ("mod", "cav", "sspa")})
    try:
        dead.read_vacuum()
        raise AssertionError("должна быть ошибка связи")
    except IOError:
        pass
    assert not dead.connected
    print("ok запуск без стенда не падает")


if __name__ == "__main__":
    main()
