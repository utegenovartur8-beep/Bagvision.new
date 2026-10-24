#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
# Install test tooling only inside BagVision; no project links, credentials or sudo.
if command -v node >/dev/null 2>&1; then
  pitch_node="$(command -v node)"
elif [[ -x /home/artur/asia/.tools/node-v22.14.0-linux-x64/bin/node ]]; then
  # Read an already installed runtime; never write to the other project.
  pitch_node=/home/artur/asia/.tools/node-v22.14.0-linux-x64/bin/node
else
  echo 'Node.js 22+ is required in PATH. No project was changed.' >&2
  exit 1
fi
export PATH="$(dirname "$pitch_node"):$PATH"
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.tools/pitch-browser/browsers"
if [[ ! -f .tools/pitch-browser/node_modules/playwright/package.json ]]; then
  npm install --prefix .tools/pitch-browser --no-audit --no-fund playwright@1.51.1
fi
if [[ ! -f .tools/pitch-browser/python/.ready ]]; then
  .venv/bin/python -m pip install --target .tools/pitch-browser/python -r tests/pitch-browser-requirements.txt
  touch .tools/pitch-browser/python/.ready
fi
"$pitch_node" .tools/pitch-browser/node_modules/playwright/cli.js install chromium
export PYTHONPATH="$PWD/.tools/pitch-browser/python${PYTHONPATH:+:$PYTHONPATH}"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
exec "$pitch_node" tests/pitch_browser.cjs "$@"
