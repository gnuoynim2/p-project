
#!/usr/bin/env bash

set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Python 실행 경로 결정
if [[ -n "${P_PROJECT_PYTHON:-}" ]]; then
    PYTHON="$P_PROJECT_PYTHON"

elif [[ -n "${CONDA_PREFIX:-}" ]]; then
    PYTHON="$CONDA_PREFIX/bin/python"

elif [[ -n "${VIRTUAL_ENV:-}" ]]; then
    PYTHON="$VIRTUAL_ENV/bin/python"

elif [[ -x "$HOME/miniconda3/envs/p-project/bin/python" ]]; then
    PYTHON="$HOME/miniconda3/envs/p-project/bin/python"

else
    PYTHON="$(command -v python3 || true)"
fi

STATE_DIR="$BASE_DIR/state"
LOCK_PATH="$STATE_DIR/automation.lock"

mkdir -p "$STATE_DIR"

if [[ ! -x "$PYTHON" ]]; then
    echo "[FAIL] Python 실행 파일 없음: $PYTHON"
    exit 1
fi

JOB="${1:-pipeline}"

if [[ $# -gt 0 ]]; then
    shift
fi

case "$JOB" in
    pipeline)
        SCRIPT="run_pipeline.py"
        ;;
    collect)
        SCRIPT="run_all.py"
        ;;
    preprocess)
        SCRIPT="run_preprocessing.py"
        ;;
    load)
        SCRIPT="load_all.py"
        ;;
    load-ai)
        SCRIPT="load_ai_results.py"
        ;;
    *)
        echo "사용법: $0 {pipeline|collect|preprocess|load|load-ai}"
        exit 1
        ;;
esac

exec 9>"$LOCK_PATH"

if ! flock -n 9; then
    echo "[STOP] 다른 자동화 작업이 실행 중입니다."
    exit 1
fi

echo "[LOCK] 공통 실행 잠금 획득"
echo "[JOB] $JOB"
echo "[SCRIPT] $SCRIPT"
echo "[TIME] $(date '+%Y-%m-%d %H:%M:%S %Z')"

cd "$BASE_DIR"

if "$PYTHON" -u "$BASE_DIR/$SCRIPT" "$@"; then
    echo "[SUCCESS] $JOB 실행 완료"
else
    RESULT=$?
    echo "[FAIL] $JOB 실행 실패: $RESULT"
    exit "$RESULT"
fi

echo "[LOCK] 작업 종료 및 잠금 해제"
