"""Фейковый стенд Tango. Запуск из папки программы:

    .venv\\Scripts\\python stands\\fake_tango.py            (ускорить время: --speed 5)

Что делает:
  1. поднимает свою базу Tango на 127.0.0.1:10000 (встроенная в PyTango, см. tango_db.py);
  2. регистрирует в ней устройства резонаторов из заготовки программы (rf2/1e2, rf3/1e3, rf4/1e4),
     у каждого mod, cav, sspa - ровно с теми атрибутами и командами, что есть у настоящих
     (см. trainer/tango_res.py), ничего лишнего;
  3. кладёт конфиг для программы: stands/run/tango.json (tango_host = 127.0.0.1:10000);
  4. запускает устройства. Ctrl+C - остановить всё (и базу тоже).

Программу - во втором терминале:  .venv\\Scripts\\python main.py stands\\run\\tango.json
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.join(HERE, "run")
PORT = 10000               # база Tango (это и есть tango_host для программы)
DEV_PORT = 10001           # сам сервер устройств
os.environ["TANGO_HOST"] = f"127.0.0.1:{PORT}"     # до import tango
sys.path.insert(0, os.path.dirname(HERE))           # папка программы: берём заготовку конфига оттуда
sys.path.insert(0, HERE)

import tango                                        # noqa: E402
from tango import AttrWriteType, DevState           # noqa: E402
from tango.server import Device, attribute, command   # noqa: E402
from tango.test_context import MultiDeviceTestContext      # noqa: E402

from plant import Plant, run_forever                # noqa: E402
from trainer import config as program_config        # noqa: E402

SERVER = "fakestand/1"      # маленькими: sqlite-база различает регистр, а клиент Tango ищет в нижнем
PLANTS = {}                                         # prefix -> Plant


def plant_of(device):
    return PLANTS[device.get_name().lower().rsplit("/", 1)[0]]


class Mod(Device):
    """Модулятор: как <prefix>/mod у настоящего стенда."""
    def init_device(self):
        super().init_device()
        self.p = plant_of(self)

    def dev_state(self):
        return getattr(DevState, self.p.state())

    @attribute(dtype=bool)
    def ModSt(self):
        return self.p.ready

    @attribute(dtype=bool)
    def ModU(self):
        return self.p.ready

    @attribute(dtype=bool)
    def ModI(self):
        return self.p.ready

    @attribute(dtype=float)
    def Ucav(self):
        return self.p.u

    @attribute(dtype=float)
    def Ifid(self):
        return self.p.i

    UcavSetpoint = attribute(dtype=float, access=AttrWriteType.READ_WRITE)
    IfidSetpoint = attribute(dtype=float, access=AttrWriteType.READ_WRITE)

    def read_UcavSetpoint(self):
        return self.p.u_set

    def write_UcavSetpoint(self, value):
        self.p.set_u(value)

    def read_IfidSetpoint(self):
        return self.p.i_set

    def write_IfidSetpoint(self, value):
        self.p.set_i(value)

    @command
    def ModOn(self):
        self.p.mod_on()

    @command
    def ModOff(self):
        self.p.mod_off()

    @command
    def RstAll(self):
        self.p.reset_all()


class Cav(Device):
    """Резонатор: <prefix>/cav - только вакуум."""
    def init_device(self):
        super().init_device()
        self.p = plant_of(self)
        self.set_state(DevState.ON)

    @attribute(dtype=float)
    def Vac(self):
        return self.p.vac


class Sspa(Device):
    """Усилитель: <prefix>/sspa - падающая и отражённая мощность."""
    def init_device(self):
        super().init_device()
        self.p = plant_of(self)
        self.set_state(DevState.ON)

    @attribute(dtype=float)
    def SspaPforw(self):
        return self.p.p_fwd

    @attribute(dtype=float)
    def SspaPrefl(self):
        return self.p.p_ref


def start_database():
    """Встроенная в PyTango база (с заплатками, см. tango_db.py) - отдельным процессом. Ждём, пока ответит."""
    log = open(os.path.join(RUN, "tango_db.log"), "w")
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "tango_db.py"), os.path.join(RUN, "db"), str(PORT)],
                            stdout=log, stderr=subprocess.STDOUT)
    for _ in range(60):
        try:
            db = tango.Database()
            db.set_timeout_millis(15000)             # встроенная база бывает медленной на старте
            return proc, db
        except tango.DevFailed:
            if proc.poll() is not None:
                sys.exit(f"База Tango не запустилась (порт {PORT} занят?)")
            time.sleep(0.5)
    proc.kill()
    sys.exit("База Tango не ответила за 30 с")


def short_path(path):
    """Путь от текущей папки (если на другом диске - полный)."""
    try:
        return os.path.relpath(path)
    except ValueError:
        return path


def write_program_config():
    """Конфиг для программы - из её же заготовки, меняем только адрес базы и папку данных."""
    path = os.path.join(RUN, "tango.json")
    if os.path.exists(path):                         # уже есть - не трогаем (там могут быть настройки окон)
        with open(path, encoding="utf-8") as f:
            return path, json.load(f)
    cfg = program_config.template("tango")
    cfg["tango_host"] = f"127.0.0.1:{PORT}"
    cfg["data_dir"] = "data"                         # stands/run/data - отдельно от настоящих записей
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=4, ensure_ascii=False)
    return path, cfg


def main():
    parser = argparse.ArgumentParser(description="Фейковый стенд Tango")
    parser.add_argument("--speed", type=float, default=1.0, help="ускорение времени физики (1 = как в жизни)")
    args = parser.parse_args()
    os.makedirs(RUN, exist_ok=True)

    path, cfg = write_program_config()
    prefixes = [r["prefix"].lower() for r in cfg["resonators"] if r.get("type") == "tango"]
    for k, prefix in enumerate(prefixes):
        PLANTS[prefix] = Plant(index=k)
    run_forever(list(PLANTS.values()), speed=args.speed)

    db_proc, db = start_database()
    classes = (Mod, Cav, Sspa)
    names = {cls: [f"{prefix}/{cls.__name__.lower()}" for prefix in prefixes] for cls in classes}
    try:
        # Сервер устройств сам базу не спрашивает (у встроенной базы PyTango слишком много багов
        # для этого) - он работает «из файла» на DEV_PORT. А в базу мы записываем, где какое
        # устройство: программа, как и на стенде, спрашивает у базы rf2/1e2/mod и получает адрес.
        info = [{"class": cls, "devices": [{"name": n} for n in names[cls]]} for cls in classes]
        with MultiDeviceTestContext(info, server_name=SERVER.split("/")[0], instance_name=SERVER.split("/")[1],
                                    host="127.0.0.1", port=DEV_PORT, process=False, timeout=30):
            util = tango.Util.instance()
            admin = util.get_dserver_device()
            # служебное устройство сервера (dserver/...) - тоже в базу: через него Taurus
            # подписывается на события; без него значения в окне программы - None, лампы тёмные
            entries = [(admin.get_name(), "DServer", util.get_dserver_ior(admin))]
            for cls in classes:
                for name in names[cls]:
                    entries.append((name, cls.__name__, util.get_device_ior(util.get_device_by_name(name))))
            for name, cls_name, ior in entries:
                dev = tango.DbDevInfo()
                dev.name, dev._class, dev.server = name, cls_name, SERVER
                db.add_device(dev)
                export = tango.DbDevExportInfo()
                export.name, export.ior = name, ior
                export.host, export.version, export.pid = "127.0.0.1", "5", os.getpid()
                db.export_device(export)
            print(f"База Tango: 127.0.0.1:{PORT}. Устройства: " + ", ".join(f"{p}/{{mod,cav,sspa}}" for p in prefixes))
            print(f"Программа:  .venv\\Scripts\\python main.py {short_path(path)}")
            print("Остановить стенд: Ctrl+C", flush=True)
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        print("Стенд остановлен")
    finally:
        db_proc.kill()


if __name__ == "__main__":
    main()
