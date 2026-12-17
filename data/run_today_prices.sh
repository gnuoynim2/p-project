#!/usr/bin/env bash

set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ -n "${P_PROJECT_PYTHON:-}" ]]; then
    PYTHON="$P_PROJECT_PYTHON"
elif [[ -n "${CONDA_PREFIX:-}" ]]; then
    PYTHON="$CONDA_PREFIX/bin/python"
elif [[ -n "${VIRTUAL_ENV:-}" ]]; then
    PYTHON="$VIRTUAL_ENV/bin/python"
elif [[ -x "$BASE_DIR/../.venv/bin/python" ]]; then
    PYTHON="$BASE_DIR/../.venv/bin/python"
else
    PYTHON="$(command -v python3)"
fi

mkdir -p "$BASE_DIR/state"

exec 9>"$BASE_DIR/state/automation.lock"

if ! flock -n 9; then
    echo "[SKIP] Another automation job is running."
    exit 75
fi

cd "$BASE_DIR"

echo "[START] Today price pipeline"
echo "[PYTHON] $PYTHON"
echo "[TIME] $(date)"

"$PYTHON" -u update_today_prices.py
"$PYTHON" -u load_today_prices.py

echo "[SUCCESS] Today price pipeline"
echo "[TIME] $(date)"
