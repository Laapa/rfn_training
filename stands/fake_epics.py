"""Фейковый стенд EPICS - как сейчас на СКИФ: у резонатора ровно два PV, оба только на чтение,
напряжение и вакуум, с теми же именами, что в рабочем конфиге (cav14, cav15). Запуск из папки программы:

    .venv\\Scripts\\python stands\\fake_epics.py            (ускорить время: --speed 5)

Уставки на стенде нет, поэтому программа здесь только смотрит: окно резонатора в режиме просмотра,
графики U, вакуума и V(U). Напряжением «крутит оператор» - этот скрипт: медленно поднимает U
от 5 до 25 кВ и опускает обратно, на краях стоит. Если вакуум сорвался в аварию - ВЧ падает,
через 10 с оператор сбрасывает, включает и продолжает чуть ниже. Физика вакуума - plant.py.

IOC слушает только 127.0.0.1. Кладёт конфиг для программы: stands/run/epics.json
(epics_ca_addr_list = 127.0.0.1). Программу - во втором терминале:

    .venv\\Scripts\\python main.py stands\\run\\epics.json

Нужен caproto (один раз):  .venv\\Scripts\\python -m pip install caproto
"""
import argparse
import asyncio
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.join(HERE, "run")
sys.path.insert(0, HERE)

from caproto.server import PVGroup, pvproperty, run   # noqa: E402

from plant import Plant, run_forever                  # noqa: E402

# как в рабочем epics_config.json: имя резонатора -> (PV напряжения, PV вакуума)
RESONATORS = {
    "cav14": ("RF-MR:CAV14:LLRF-CavityVoltage:Mea", "PS-SA7:RG1:RK2:IPC1_2-I:Mea"),
    "cav15": ("RF-MR:CAV15:LLRF-CavityVoltage:Mea", "PS-SA7:RG1:RK1:IPC3_3-I:Mea"),
}

U_LOW, U_HIGH = 5.0, 25.0     # между чем оператор гоняет напряжение, кВ
RAMP = 0.1                    # кВ/с
DWELL = 20.0                  # сколько стоит на краях, с
RECOVER = 10.0                # через сколько после аварии сбрасывает и включает, с


class Operator:
    """Человек у пульта: плавно водит уставку туда-обратно, после аварии - сброс и включение."""
    def __init__(self, plant, start, direction):
        self.p, self.u, self.dir = plant, start, direction
        self.wait = 0.0           # стоим (на краю или после аварии)
        self.p.set_u(self.u)

    def step(self, dt):
        if self.p.fault:
            if self.wait <= 0:
                self.wait = RECOVER
            self.wait -= dt
            if self.wait <= 0:
                self.p.reset_all()
                self.u = max(U_LOW, self.u - 2.0)       # после аварии - чуть ниже
                self.p.set_u(self.u)
                self.p.mod_on()
            return
        if self.wait > 0:
            self.wait -= dt
            return
        self.u += self.dir * RAMP * dt
        if not U_LOW <= self.u <= U_HIGH:
            self.u = min(max(self.u, U_LOW), U_HIGH)
            self.dir, self.wait = -self.dir, DWELL
        self.p.set_u(self.u)


def make_ioc(names):
    """Группа PV: только то, что есть на стенде - по два PV на резонатор, оба только на чтение."""
    props = {}
    for k, (u_name, vac_name) in enumerate(names):
        props[f"u{k}"] = pvproperty(value=0.0, name=u_name, read_only=True, precision=3)
        props[f"vac{k}"] = pvproperty(value=1e-9, name=vac_name, read_only=True, precision=3)
    return type("Stand", (PVGroup,), props)(prefix="")


def write_program_config():
    """Конфиг для программы. Уже есть - не трогаем (там настройки окон, графиков)."""
    path = os.path.join(RUN, "epics.json")
    if not os.path.exists(path):
        cfg = {
            "epics_ca_addr_list": "127.0.0.1",
            "data_dir": "data",                      # stands/run/data - отдельно от настоящих записей
            "resonators": [{"name": name, "type": "epics", "pv": {"Ucav": u, "Vac": v}}
                           for name, (u, v) in RESONATORS.items()],
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=4, ensure_ascii=False)
    return path


def main():
    parser = argparse.ArgumentParser(description="Фейковый стенд EPICS")
    parser.add_argument("--speed", type=float, default=1.0, help="ускорение времени (1 = как в жизни)")
    args = parser.parse_args()
    os.makedirs(RUN, exist_ok=True)
    path = write_program_config()

    plants = [Plant(index=k, u_set=U_LOW) for k in range(len(RESONATORS))]
    operators = [Operator(p, U_LOW + 6.0 * k, +1) for k, p in enumerate(plants)]
    run_forever(plants, speed=args.speed, before_step=lambda dt: [o.step(dt) for o in operators])
    ioc = make_ioc(list(RESONATORS.values()))

    async def publish(async_lib):
        """Раз в 0.2 с выкладываем состояние физики в PV."""
        async def loop():
            while True:
                for k, p in enumerate(plants):
                    await getattr(ioc, f"u{k}").write(p.u)
                    await getattr(ioc, f"vac{k}").write(p.vac)
                await asyncio.sleep(0.2)
        asyncio.get_running_loop().create_task(loop())

    print("IOC на 127.0.0.1. PV: " + ", ".join(n for pair in RESONATORS.values() for n in pair))
    print(f"Программа:  .venv\\Scripts\\python main.py {os.path.relpath(path)}")
    print("Остановить стенд: Ctrl+C", flush=True)
    try:
        run(ioc.pvdb, interfaces=["127.0.0.1"], startup_hook=publish)
    except KeyboardInterrupt:
        print("Стенд остановлен")


if __name__ == "__main__":
    main()
