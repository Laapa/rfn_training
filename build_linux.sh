#!/bin/bash
# Сборка программы под Linux. Результат: dist/Training/Training (папку dist/Training копировать целиком)
# и архив dist/Training-linux.tar.gz.
# Нужен Python 3.12 и окружение .venv:  python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
# Сборка запустится на Linux с glibc не старее, чем у пакетов Python (2.17), если собирать «переносимым»
# Python (например, uv python install 3.12); системный Python новой системы может поднять эту планку.
set -e
cd "$(dirname "$0")"
PY=.venv/bin/python
[ -x "$PY" ] || { echo "Нет окружения .venv: python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
$PY -c "import tango, taurus, PyQt5, pyqtgraph, epics" || { echo "В .venv не хватает пакетов: .venv/bin/pip install -r requirements.txt"; exit 1; }
$PY -m PyInstaller --version >/dev/null 2>&1 || $PY -m pip install pyinstaller
$PY -m PyInstaller --noconfirm training.spec
cp README_LINUX.txt docs/SETUP_STAND.txt dist/Training/
$PY -c "from trainer import config; config.write_templates('dist/Training')"   # заготовки настроек - заполнить до запуска
tar -czf dist/Training-linux.tar.gz -C dist Training
echo "Готово: dist/Training/Training  и  dist/Training-linux.tar.gz"
