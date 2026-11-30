# Тренировка резонаторов — заметки для ассистента

Перед работой прочитай **docs/HANDOFF.md** — там полное состояние проекта: цель, окружение пользователя,
атрибуты стенда, решения по алгоритму, архитектура, история дизайна, Taurus, EPICS,
что проверено и что нет, открытые вопросы и договорённости.

Коротко: PyQt5 + pyqtgraph + Taurus (только показ Tango) + PyTango 9.5.1 + pyepics 3.5.10 (Python 3.12, Windows у пользователя);
алгоритм в trainer/core.py; переходники trainer/tango_res.py и trainer/epics_res.py; окно резонатора gui/panel.py.
Фейки и симулятор удалены 30.11 (вернуть: git checkout f2767e3 -- fake_server trainer/sim.py run_sim.py).
Отвечать по-русски. Ветка claude/busy-cannon-llmzmp, коммитить и пушить после каждого шага.
Старые skif.py, dio.py, config.json, ui/skif.ui — образец, не трогать.
