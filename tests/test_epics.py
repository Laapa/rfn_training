"""Проверка EpicsResonator на минимальном тестовом IOC (tests/epics_ioc.py, caproto).
Нужны pyepics и caproto (pip install caproto - только для проверок). Запуск:  python -m tests.test_epics
(IOC поднимается на отдельном порту 5099 и только на 127.0.0.1 - сеть и настоящие IOC не задевает)"""
import os
import subprocess
import sys
import time

PORT = "5099"
os.environ.update(EPICS_CA_ADDR_LIST="127.0.0.1", EPICS_CA_AUTO_ADDR_LIST="NO",
                  EPICS_CA_SERVER_PORT=PORT, EPICS_CAS_SERVER_PORT=PORT)

from trainer.core import Trainer, Settings, MANUAL          # noqa: E402
from trainer.epics_res import EpicsResonator, pv_names       # noqa: E402
from trainer.worker import Worker                            # noqa: E402

IOC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "epics_ioc.py")


def main():
    assert pv_names("RF2")["Vac"] == "RF2:CAV:Vac"
    assert pv_names("RF2", {"Vac": "X:Y"})["Vac"] == "X:Y"
    print("ok имена PV по шаблону и замены из config")

    ioc = subprocess.Popen([sys.executable, IOC],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        res = EpicsResonator("RF2")
        for _ in range(40):                  # ждём, пока IOC поднимется
            try:
                res.read_vacuum()
                break
            except IOError:
                time.sleep(0.5)
        m = res.read_measurements()
        assert m["ready"] and m["rf_on"] and not m["fault"] and m["agc_u"] and not m["agc_i"], m
        assert 0 < res.read_vacuum() < 1e-8
        print("ok чтение PV:", m)

        res.set_current(2.5)
        assert res.read_current() == 2.5
        res.mod_off()
        assert not res.read_ready()
        res.mod_on()
        assert res.read_ready()
        res.reset_all()
        print("ok запись уставок и команды ModOn/ModOff/RstAll")

        tr = Trainer(res, Settings(low=0, high=1, step=0.5, response_delay=1), log=print)
        assert tr.enable(0)
        for t in range(10):
            tr.tick(t)
        assert res.read_setpoint() == 1 and tr.finished
        print("ok тренировка 0 -> 1 кВ через EPICS")

        # три резонатора, у каждого свой поток, все впервые подключаются одновременно -
        # раньше библиотека CA от этого падала (программа молча закрывалась)
        workers = [Worker(Trainer(EpicsResonator(p), Settings(), log=lambda m: None), 200)
                   for p in ("RF2", "RF3", "RF4")]
        for w in workers:
            w.start()
        time.sleep(3)
        assert all(w.snapshot and w.snapshot.m for w in workers), [w.snapshot for w in workers]
        print("ok три резонатора в трёх потоках одновременно")

        # датчик вакуума выключили: IOC отдаёт 0 с пометкой INVALID. 0 - это «идеальный вакуум»,
        # поверь программа ему - AUTO полез бы вверх вслепую. Должно быть «нет связи» -> MANUAL
        res.set_voltage(0.0)
        tr2 = Trainer(res, Settings(low=0, high=5, step=0.5, response_delay=0), log=print)
        assert tr2.enable(200)
        import epics
        epics.caput("RF2:CAV:GaugeOff", 1, wait=True)
        try:
            res.read_vacuum()
            raise AssertionError("0 с INVALID нельзя принимать за вакуум")
        except IOError as e:
            assert "INVALID" in str(e), e
        u0 = res.read_setpoint()
        for t in range(201, 206):
            tr2.tick(t)
        assert tr2.state == MANUAL and "INVALID" in tr2.error and res.read_setpoint() == u0, (tr2.state, tr2.error)
        epics.caput("RF2:CAV:GaugeOff", 0, wait=True)
        assert res.read_vacuum() > 0
        print("ok датчик вакуума выключен (0, INVALID) -> «нет связи», MANUAL, уставку не тронули")

        # «Только просмотр»: читать можно, любая запись - ошибка, в стенд ничего не уходит
        u0 = res.read_setpoint()
        res.read_only = True
        for action in (lambda: res.set_voltage(u0 + 1), lambda: res.set_current(9), res.mod_off, res.reset_all):
            try:
                action()
                raise AssertionError("в режиме просмотра запись должна быть запрещена")
            except IOError as e:
                assert "только просмотр" in str(e)
        assert res.read_setpoint() == u0 and res.read_ready()
        res.read_only = False
        print("ok только просмотр: чтение работает, запись запрещена")

        # «Только графики», как на СКИФ: у резонатора только напряжение и вакуум, без prefix
        view = EpicsResonator(pv={"Ucav": "RF-MR:CAV15:LLRF-CavityVoltage:Mea",
                                  "Vac": "PS-SA7:RG1:RK2:IPC1_2-I:Mea"})
        m = view.read_measurements()
        assert 100 <= m["u"] <= 160 and 0 < view.read_vacuum() < 1e-7, m     # тестовый IOC их плавно меняет
        assert m["i"] is None and m["ready"] is None and m["p_fwd"] is None and not m["fault"], m
        assert view.read_setpoint() is None and view.read_current() is None and view.read_ready()
        assert not view.can_train and res.can_train     # без PV уставки - только просмотр
        try:
            view.set_voltage(1.0)
            raise AssertionError("без PV уставки запись невозможна")
        except IOError as e:
            assert "не задан PV" in str(e), e
        print("ok только напряжение и вакуум (как на СКИФ): читается, остального нет - None")

        res.set_voltage(0.5)
        assert tr.enable(100)
    finally:
        ioc.kill()
        ioc.wait()
    time.sleep(1)
    tr.tick(101)
    assert tr.state == MANUAL and not res.connected
    print("ok обрыв связи -> MANUAL")

    dead = EpicsResonator("NOPE")            # стенда нет: создать можно, чтение - понятная ошибка
    try:
        dead.read_vacuum()
        raise AssertionError("должна быть ошибка связи")
    except IOError as e:
        print("ok нет стенда:", e)


if __name__ == "__main__":
    main()
