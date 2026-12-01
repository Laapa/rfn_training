import json
import os
import sys

BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.getcwd()
PATH = os.path.join(BASE, "training_config.json")
STACK_FILES = {"tango": "tango_config.json", "epics": "epics_config.json"}

DEFAULTS = {
    "tick_ms": 1000,
    "vac_coeff": 1500.0,
    "r_sh": 3.19e6,
    "u_otr_max": 6.0,
    "history_s": 7200,
    "data_dir": "data",
    "u_max_kv": 30.0,
    "i_max_a": 10.0,
    "tango_host": "",
    "epics_ca_addr_list": "",
    "resonators": [],
}

RESONATORS = {
    "tango": [{"name": f"Резонатор {k}", "type": "tango", "prefix": f"rf{k}/1e{k}"} for k in (2, 3, 4)],
    "epics": [
        {"name": "cav14", "type": "epics",
         "pv": {"Ucav": "RF-MR:CAV14:LLRF-CavityVoltage:Mea", "Vac": "PS-SA7:RG1:RK2:IPC1_2-I:Mea"}},
        {"name": "cav15", "type": "epics",
         "pv": {"Ucav": "RF-MR:CAV15:LLRF-CavityVoltage:Mea", "Vac": "PS-SA7:RG1:RK1:IPC3_3-I:Mea"}},
    ],
}


def template(kind):
    return json.loads(json.dumps({**DEFAULTS, "resonators": RESONATORS[kind]}))


def write_templates(folder):
    for kind, name in STACK_FILES.items():
        path = os.path.join(folder, name)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(template(kind), f, indent=4, ensure_ascii=False)


def load(path=None, kind="tango"):
    global PATH
    if path:
        PATH = os.path.abspath(path)
    if os.path.exists(PATH):
        with open(PATH, encoding="utf-8") as f:
            config = {**DEFAULTS, **json.load(f)}
        message = f"Настройки прочитаны из {PATH}"
    else:
        config = template(kind)
        with open(PATH, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=4, ensure_ascii=False)
        message = f"Файл {PATH} не найден - создан с настройками по умолчанию"
    config["data_dir"] = os.path.join(os.path.dirname(PATH), config["data_dir"])
    return config, message


def save(config):
    data = dict(config)
    try:
        data["data_dir"] = os.path.relpath(config["data_dir"], os.path.dirname(PATH))
    except ValueError:
        pass
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
