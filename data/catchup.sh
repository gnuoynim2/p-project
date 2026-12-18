#!/usr/bin/env bash
# 14시 정규 실행이 빠진 날 따라잡기 (서버가 꺼져 있었거나 실패한 경우)
# 서버가 켜질 때(@reboot)와 15:30~23:30 매시 30분에 cron 이 부름
#   - 14:05 전이면 아무것도 안 함 (14시 정규 실행에 맡김)
#   - 오늘 '전체 파이프라인 성공' 기록이 있으면 아무것도 안 함
#   - 하루 최대 3번까지만 시도 (계속 실패할 때 무한 반복 방지)
set -u
BASE_DIR="${BASE_DIR:-/home/ubuntu/p-project-integration/data}"
LOG="$BASE_DIR/logs/pipeline.log"
TODAY="$(date +%F)"
STATE="$BASE_DIR/state/catchup_$TODAY"
MAX_TRY=3

if [ "$(date +%H%M)" -lt 1405 ]; then exit 0; fi
if grep -q "^$TODAY .*전체 파이프라인 성공" "$LOG" 2>/dev/null; then exit 0; fi
n="$(cat "$STATE" 2>/dev/null || echo 0)"
if [ "$n" -ge "$MAX_TRY" ]; then exit 0; fi
echo $((n + 1)) > "$STATE"
echo "[CATCHUP] $(date '+%F %T %Z') 오늘 성공 기록이 없어 따라잡기 실행 ($((n + 1))/$MAX_TRY)"
exec /bin/bash "$BASE_DIR/run_job.sh" pipeline
