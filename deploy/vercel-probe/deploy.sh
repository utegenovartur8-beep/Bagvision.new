#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
# Never call the Vercel CLI from the repository root or reuse another .vercel link.
exec .venv/bin/python deploy/vercel-probe/deploy.py
