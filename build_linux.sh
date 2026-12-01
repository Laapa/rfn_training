#!/bin/bash
set -e
cd "$(dirname "$0")"
PY=.venv/bin/python
[ -x "$PY" ] || { echo "Нет окружения .venv: python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
$PY -c "import tango, taurus, PyQt5, pyqtgraph, epics" || { echo "В .venv не хватает пакетов: .venv/bin/pip install -r requirements.txt"; exit 1; }
$PY -m PyInstaller --version >/dev/null 2>&1 || $PY -m pip install pyinstaller
$PY -m PyInstaller --noconfirm training.spec
cp README_LINUX.txt dist/Training/
$PY -c "from trainer import config; config.write_templates('dist/Training')"
tar -czf dist/Training-linux.tar.gz -C dist Training
echo "Готово: dist/Training/Training  и  dist/Training-linux.tar.gz"
