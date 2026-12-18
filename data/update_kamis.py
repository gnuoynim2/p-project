from log_config import setup_logging
import argparse
import logging
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import collect_kamis as K
import collect_bydate as B


BASE = Path(__file__).resolve().parent

CSV_PATH = BASE / "raw" / "kamis" / "kamis_bydate.csv"
BACKUP_DIR = BASE / "backups" / "kamis"
LOG_DIR = BASE / "logs"

KEYS = [
    "date",
    "cls",
    "category",
    "item_code",
    "kind_code",
    "rank_code",
    "unit"
]

KST = ZoneInfo("Asia/Seoul")

LOG_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

setup_logging("kamis.log")


def update(lookback=7, dry_run=False):

    if not K.KEY or not K.CID:
        raise RuntimeError("KAMIS 인증 정보가 없습니다.")

    if not CSV_PATH.exists():
        raise FileNotFoundError(CSV_PATH)

    old = pd.read_csv(CSV_PATH, dtype=str)

    if list(old.columns) != B.FIELDS:
        raise RuntimeError("기존 CSV 컬럼이 일치하지 않습니다.")

    dates = pd.to_datetime(old["date"], errors="raise")

    if dates.empty or dates.isna().any():
        raise RuntimeError("기존 CSV 날짜를 확인해 주세요.")

    end = datetime.now(KST).date() - timedelta(days=1)

    jobs = []

    # 부류 및 소매·도매별 마지막 날짜 확인
    for cls_code, cls_name in K.CLS.items():
        for cat_code, cat_name in K.CATEGORIES.items():

            mask = (
                (old["cls"] == cls_name)
                & (old["category"] == cat_name)
            )

            last = dates[mask].max()

            if pd.isna(last):
                raise RuntimeError(
                    f"기존 데이터 없음: {cls_name} {cat_name}"
                )

            start = last.date() - timedelta(days=lookback)

            if last.date() > end:
                raise RuntimeError("기존 데이터에 미래 날짜가 있습니다.")

            current = start

            while current <= end:
                if current.weekday() < 5:
                    jobs.append((current, cls_code, cat_code))

                current += timedelta(days=1)

    jobs.sort()

    logging.info("기존 데이터: %s행", f"{len(old):,}")
    logging.info("마지막 날짜: %s", dates.max().date())
    logging.info("수집 종료일: %s", end)
    logging.info("예정 API 요청: %d회", len(jobs))

    if dry_run:
        logging.info("테스트 모드: API 호출 및 CSV 수정 없음")
        return

    collected = []

    # 기존 API 호출 함수 재사용
    for i, (day, cls, cat) in enumerate(jobs, 1):

        # 일시적인 비정상 API 응답 재시도
        for attempt in range(6):
            rows, rc, first = B.fetch(cls, cat, day)

            if rc != "unknown":
                break

            if attempt < 5:
                wait = min(5 * (2 ** attempt), 60)

                logging.warning(
                    "KAMIS 비정상 응답: %s %s %s, "
                    "code=%s, 재시도 %d/5 (%d초 대기)",
                    day, cls, cat, rc, attempt + 1, wait
                )

                time.sleep(wait)

        if rc not in ("000", "001"):
            raise RuntimeError(
                f"API 오류: {day} {cls} {cat}, code={rc}"
            )

        if rc == "000":
            if first is None or first > day or (day - first).days > 10:
                raise RuntimeError(
                    f"날짜 불일치: {day} -> {first}"
                )

        if rows:
            collected.extend(rows)

        logging.info(
            "[%d/%d] %s %s %s: %d행",
            i, len(jobs), day,
            K.CLS[cls], K.CATEGORIES[cat], len(rows)
        )

        time.sleep(2)

    if not collected:
        logging.warning("수집된 데이터가 없어 기존 CSV를 유지합니다.")
        return

    new = pd.DataFrame(collected, columns=B.FIELDS).astype("string")

    new_dates = pd.to_datetime(new["date"], errors="raise")
    req_dates = pd.to_datetime(new["req_date"], errors="raise")

    if new_dates.isna().any() or req_dates.isna().any():
        raise RuntimeError("신규 데이터 날짜 누락")

    if (
        (new_dates > req_dates)
        | ((req_dates - new_dates).dt.days > 10)
    ).any():
        raise RuntimeError("신규 데이터 날짜 범위 오류")

    prices = pd.to_numeric(new["price"], errors="raise")

    if prices.isna().any() or (prices < 0).any():
        raise RuntimeError("신규 가격 데이터 오류")

    if new[KEYS].isna().any().any():
        raise RuntimeError("신규 데이터 식별 키 누락")

    # 기존 데이터와 신규 데이터 병합
    merged = pd.concat([old, new], ignore_index=True)

    before = len(merged)

    merged = merged.sort_values(
        "req_date",
        kind="stable"
    )

    merged = merged.drop_duplicates(
        subset=KEYS,
        keep="last"
    )

    merged = merged.sort_values(KEYS).reset_index(drop=True)

    removed = before - len(merged)

    # 기존 식별 키가 손실되지 않았는지 확인
    old_unique = old.drop_duplicates(subset=KEYS)

    if len(merged) < len(old_unique):
        raise RuntimeError("기존 데이터 손실 가능성이 있습니다.")

    # 기존 CSV 백업
    timestamp = datetime.now(KST).strftime("%Y%m%d_%H%M%S_%f")

    backup = BACKUP_DIR / f"kamis_bydate_{timestamp}.csv"

    shutil.copy2(CSV_PATH, backup)

    # 임시 파일 저장 후 기존 CSV 교체
    temp = CSV_PATH.with_suffix(".tmp")

    merged.to_csv(
        temp,
        index=False,
        encoding="utf-8-sig"
    )

    temp.replace(CSV_PATH)

    logging.info("신규 수집: %s행", f"{len(new):,}")
    logging.info("중복 제거: %s행", f"{removed:,}")
    logging.info("최종 데이터: %s행", f"{len(merged):,}")
    logging.info("마지막 날짜: %s", merged["date"].max())
    logging.info("백업 파일: %s", backup)
    logging.info("KAMIS 갱신 완료")


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--lookback",
        type=int,
        default=7
    )

    parser.add_argument(
        "--dry-run",
        action="store_true"
    )

    args = parser.parse_args()

    if args.lookback < 0:
        parser.error("--lookback은 0 이상이어야 합니다.")

    try:
        update(args.lookback, args.dry_run)

    except Exception as exc:

        logging.error(
            "KAMIS 갱신 실패: %s",
            str(exc) if isinstance(exc, RuntimeError)
            and str(exc).startswith(("API 오류:", "날짜 불일치:"))
            else type(exc).__name__
        )

        raise SystemExit(1)
