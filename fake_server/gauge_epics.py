"""Выключить/включить датчик вакуума на EPICS-фейке:
    python fake_server/gauge_epics.py RF2 off     Vac = 0 с пометкой INVALID («не верь мне»)
    python fake_server/gauge_epics.py RF2 on
Программа должна принять это за «нет связи» (AUTO выключится, «Авария»), а НЕ за идеальный вакуум."""
import os
import sys

os.environ.setdefault("EPICS_CA_ADDR_LIST", "127.0.0.1")      # фейк слушает только этот компьютер
os.environ.setdefault("EPICS_CA_AUTO_ADDR_LIST", "NO")

import epics                                                   # noqa: E402

prefix = sys.argv[1] if len(sys.argv) > 1 else "RF2"
off = (sys.argv[2] if len(sys.argv) > 2 else "off") == "off"
ok = epics.caput(f"{prefix}:CAV:GaugeOff", int(off), wait=True, timeout=2)
print(f"Датчик вакуума {prefix} {'выключен' if off else 'включен'}" if ok else f"Нет ответа от {prefix} - фейк запущен?")
