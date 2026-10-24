#!/bin/bash
# An isolated empty database for an explicitly requested temporary demonstration.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    echo "Не найден .venv/bin/python; сначала подготовьте окружение."
    exit 1
fi
mkdir -p data
bagvision_demo_dir=$(mktemp -d "$PWD/data/quick-tunnel-demo.XXXXXX")
echo "Отдельная демонстрационная база: $bagvision_demo_dir/demo.sqlite3"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
exec .venv/bin/python -m backend.main --engine neural --model small \
    --device cpu --host 127.0.0.1 --port 8001 \
    --db "$bagvision_demo_dir/demo.sqlite3"
