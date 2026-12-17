"""Файлы настроек рядом с программой (рядом с exe, если собрано в exe):
    tango_config.json  - стенд через Tango      } при запуске программа спрашивает,
    epics_config.json  - стенд через EPICS (CA) } какой из них взять (main.py)
Нет файла - создаём со значениями по умолчанию и резонаторами нужного типа.
Другой файл можно указать при запуске (тогда без вопроса):  python main.py мой_стенд.json"""
import json
import os
import sys

# папка программы: рядом с exe (если собрано PyInstaller'ом) или текущая папка
BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.getcwd()
PATH = os.path.join(BASE, "training_config.json")
STACK_FILES = {"tango": "tango_config.json", "epics": "epics_config.json"}   # выбор при запуске

DEFAULTS = {
    "intro": True,          # интро с гербом при запуске (3 с, пропуск - клик или клавиша); false - выключить
    "tick_ms": 1000,       # как часто опрашивать стенд и шагать алгоритмом, мс (dt и Timeout - всегда в настоящих секундах)
    "vac_coeff": 1500.0,    # ток насоса (А) = Торр * vac_coeff - только для колонки в .dat, как в старой программе
    "r_sh": 3.19e6,         # шунтовое сопротивление, Ом (для U НО)
    "u_otr_max": 6.0,       # отражённая мощность выше этого - красным, кВт
    "history_s": 7200,      # сколько секунд держать на графиках (x_time)
    "data_dir": "data",     # куда писать .dat
    "i_max_a": 10.0,        # предел уставки I фидера (IfidSetpoint 0..10 А)
    "tango_host": "",       # например "host:10000"; пусто - берётся из переменной TANGO_HOST
    # EPICS: где искать IOC, например "10.0.0.5 10.0.0.6"; пусто - из переменной EPICS_CA_ADDR_LIST
    # (или широковещательный поиск в своей подсети)
    "epics_ca_addr_list": "",
    # type: "tango" - резонатор через Tango, "epics" - через EPICS (в одном файле можно вперемешку).
    # Для epics: prefix - начало имён PV (RF2 -> RF2:MOD:Ucav ...), "pv": {...} - заменить отдельные имена
    # prefix: начало имени устройств, prefix/mod, prefix/cav, prefix/sspa (у резонаторов отличается цифрами)
    # settings: настройки окна (Low, High, пороги...) - программа сама сохраняет их сюда
    "resonators": [],       # см. RESONATORS
}

# резонаторы в новом файле настроек - по типу (префиксы rf3/rf4 и имена PV - пока догадка, поправить в файле)
RESONATORS = {
    "tango": [{"name": f"Резонатор {k}", "type": "tango", "prefix": f"rf{k}/1e{k}"} for k in (2, 3, 4)],
    # EPICS - СКИФ, данные от коллег (01.12): пока только напряжение и вакуум -> окна в режиме просмотра.
    # Номера CAV в первом письме были перепутаны - исправлено (cav14 -> CAV14). Вакуум IPC...-I - похоже ток насоса.
    "epics": [
        {"name": "cav14", "type": "epics",
         "pv": {"Ucav": "RF-MR:CAV14:LLRF-CavityVoltage:Mea", "Vac": "PS-SA7:RG1:RK2:IPC1_2-I:Mea"}},
        {"name": "cav15", "type": "epics",
         "pv": {"Ucav": "RF-MR:CAV15:LLRF-CavityVoltage:Mea", "Vac": "PS-SA7:RG1:RK1:IPC3_3-I:Mea"}},
    ],
}


def template(kind):
    """Заготовка файла настроек с резонаторами нужного типа ("tango" или "epics")."""
    return json.loads(json.dumps({**DEFAULTS, "resonators": RESONATORS[kind]}))   # копия, DEFAULTS не портим


def write_templates(folder):
    """Положить заготовки tango_config.json и epics_config.json в папку (если их там ещё нет).
    Вызывается при сборке: так файлы есть сразу после распаковки, и их можно заполнить до первого запуска."""
    for kind, name in STACK_FILES.items():
        path = os.path.join(folder, name)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(template(kind), f, indent=4, ensure_ascii=False)


def intro_enabled(path=None):
    """Показывать ли интро. Оно идёт ДО выбора Tango/EPICS, когда файл настроек ещё не выбран, поэтому
    смотрим файл из командной строки, а без него - оба файла: "intro": false в любом из них выключает интро."""
    paths = [path] if path else [os.path.join(BASE, name) for name in STACK_FILES.values()]
    for p in paths:
        try:
            with open(p, encoding="utf-8") as f:
                if json.load(f).get("intro", True) is False:
                    return False
        except (OSError, ValueError, AttributeError):   # нет файла или он испорчен - не повод не показывать
            pass
    return True


def load(path=None, kind="tango"):
    """Возвращает (config, сообщение). path - другой файл настроек (необязательно);
    kind - какие резонаторы записать, если файла ещё нет: "tango" или "epics"."""
    global PATH
    if path:
        PATH = os.path.abspath(path)
    if os.path.exists(PATH):
        with open(PATH, encoding="utf-8") as f:
            config = {**DEFAULTS, **json.load(f)}      # новые параметры подтянутся из DEFAULTS
        config.pop("u_max_kv", None)    # верхнего предела U больше нет (установки разные) - из старых файлов убираем
        message = f"Настройки прочитаны из {PATH}"
    else:
        config = template(kind)
        with open(PATH, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=4, ensure_ascii=False)
        message = f"Файл {PATH} не найден - создан с настройками по умолчанию"
    config["data_dir"] = os.path.join(os.path.dirname(PATH), config["data_dir"])   # data - рядом с настройками
    return config, message


def save(config):
    data = dict(config)
    try:
        data["data_dir"] = os.path.relpath(config["data_dir"], os.path.dirname(PATH))   # хранить коротко
    except ValueError:      # Windows: папка данных на другом диске (D:\ а config на C:\) - храним полный путь
        pass
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
