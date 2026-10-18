#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
python_bin="${BAGVISION_PYTHON:-python3}"
"$python_bin" -c 'import sys; assert sys.version_info >= (3, 10), "Нужен Python 3.10+; рекомендуется 3.12."'
"$python_bin" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements-neural.txt
.venv/bin/python -m backend.prepare_models --model "${BAGVISION_MODEL:-small}" "$@"
echo "Готово. Запуск: bash start-neural.command"
