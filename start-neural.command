#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    echo "Сначала выполните: bash setup-neural.command"
    exit 1
fi
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export PYTORCH_ENABLE_MPS_FALLBACK=1
echo "Загружаем модели. После запуска откройте адрес, указанный сервером."
exec .venv/bin/python -m backend.main --engine neural --model "${BAGVISION_MODEL:-small}" \
    --device "${BAGVISION_DEVICE:-auto}" --port "${BAGVISION_PORT:-8001}" \
    --db data/neural.sqlite3 "$@"
