from log_config import setup_logging
import argparse
import calendar
import logging
import math
import re
import shutil
import time

from collections import defaultdict
from datetime import datetime, date
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import collect_wipan as W


BASE = Path(__file__).resolve().parent

RAW_DIR = BASE / "raw" / "wipan"
DAILY_PATH = RAW_DIR / "wipan_daily.csv"
MARKET_PATH = RAW_DIR / "wipan_market_daily.csv"

BACKUP_DIR = BASE / "backups" / "wipan"
LOG_DIR = BASE / "logs"

DAILY_KEYS = ["date", "code", "item", "state"]

MARKET_KEYS = [
    "date", "market", "code", "item", "state"
]

PAGE_SIZE = 5000
KST = ZoneInfo("Asia/Seoul")

CALLS = 0

BACKUP_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

setup_logging("wipan.log")


# 월별 API 목록 확인
def get_monthly_files():

    files = {}

    for e in W.endpoints():

        match = re.search(
            r"_(\d{8})$", e["name"]
        )

        if not match:
            raise RuntimeError("월별 파일명 형식 변경")

        file_date = datetime.strptime(
            match.group(1), "%Y%m%d"
        ).date()

        month = file_date.strftime("%Y-%m")

        if month in files:
            raise RuntimeError(
                f"동일 월 API 중복: {month}"
            )

        files[month] = e

    if not files:
        raise RuntimeError("월별 API 목록이 비어 있습니다.")

    return files


# API 페이지 요청 및 응답 검증
def fetch_page(path, page):

    global CALLS

    for attempt in range(4):

        try:

            CALLS += 1

            response = requests.get(
                W.BASE + path,
                params={
                    "page": page,
                    "perPage": PAGE_SIZE,
                    "returnType": "JSON",
                    "serviceKey": W.KEY
                },
                timeout=120
            )

            response.raise_for_status()

            js = response.json()

            rows = js.get("data")

            if not isinstance(rows, list):
                raise ValueError("data 필드 누락")

            total = int(js["totalCount"])

            if total <= 0:
                raise ValueError("전체 행 수 오류")

            if int(js["page"]) != page:
                raise ValueError("페이지 번호 불일치")

            if int(js["perPage"]) != PAGE_SIZE:
                raise ValueError("페이지 크기 불일치")

            if int(js["currentCount"]) != len(rows):
                raise ValueError("응답 행 수 불일치")

            expected = min(
                PAGE_SIZE,
                total - (page - 1) * PAGE_SIZE
            )

            if expected <= 0 or len(rows) != expected:
                raise ValueError("페이지 데이터 누락")

            return rows, total

        except (
            requests.RequestException,
            ValueError,
            KeyError,
            TypeError
        ):

            if attempt == 3:
                raise RuntimeError(
                    f"API 수집 실패: {page}페이지"
                ) from None

            time.sleep(3 * (attempt + 1))


# 숫자 데이터 검증
def number(value):

    result = float(
        W.clean(value).replace(",", "")
    )

    if not math.isfinite(result):
        raise RuntimeError("숫자 데이터 오류")

    return result


# 월별 원본 수집 및 집계
def collect_month(month, endpoint):

    daily = defaultdict(lambda: [0.0, 0, 0])
    markets = defaultdict(lambda: [0.0, 0])

    page = 1
    total = None
    received = 0

    while total is None or received < total:

        rows, page_total = fetch_page(
            endpoint["path"], page
        )

        if total is None:
            total = page_total

        elif total != page_total:
            raise RuntimeError(
                "수집 도중 전체 행 수 변경"
            )

        page_daily = defaultdict(
            lambda: [0.0, 0.0, 0]
        )

        page_market = defaultdict(
            lambda: [0.0, 0.0]
        )

        for row in rows:

            d = W.norm_date(row.get("위판일자"))
            code = W.clean(row.get("수산물표준코드"))
            item = W.clean(row.get("수산물표준코드명"))
            state = W.clean(row.get("어종상태명"))
            market = W.clean(row.get("위판장명"))

            if not all([d, code, item, state, market]):
                raise RuntimeError("식별 데이터 누락")

            if date.fromisoformat(d).strftime("%Y-%m") != month:
                raise RuntimeError("위판일자와 수집 월 불일치")

            kg = number(row.get("위판중량"))
            amount = number(row.get("위판금액"))

            dk = (d, code, item, state)
            mk = (d, market, code, item, state)

            page_daily[dk][0] += kg
            page_daily[dk][1] += amount
            page_daily[dk][2] += 1

            page_market[mk][0] += kg
            page_market[mk][1] += amount

        # 기존 수집기와 동일한 페이지별 반올림
        for key, values in page_daily.items():

            daily[key][0] += round(values[0], 1)
            daily[key][1] += round(values[1])
            daily[key][2] += values[2]

        for key, values in page_market.items():

            markets[key][0] += round(values[0], 1)
            markets[key][1] += round(values[1])

        received += len(rows)

        logging.info(
            "%s [%d/%d] 누적 원본: %s/%s행",
            month,
            page,
            math.ceil(total / PAGE_SIZE),
            f"{received:,}",
            f"{total:,}"
        )

        page += 1

        time.sleep(0.3)

    if received != total:
        raise RuntimeError("전체 원본 행 수 불일치")

    daily_rows = [
        (*key, round(v[0], 1), v[1], v[2])
        for key, v in daily.items()
    ]

    market_rows = [
        (*key, round(v[0], 1), v[1])
        for key, v in markets.items()
    ]

    daily_df = pd.DataFrame(
        daily_rows, columns=W.DAILY_F
    )

    market_df = pd.DataFrame(
        market_rows, columns=W.MARKET_F
    )

    if daily_df["n_rows"].sum() != total:
        raise RuntimeError("집계 원본 건수 불일치")

    validate_month(
        month, daily_df, market_df, page - 1
    )

    return daily_df, market_df


# 신규 월 데이터 검증
def validate_month(month, daily, markets, pages):

    if daily.empty or markets.empty:
        raise RuntimeError("집계 결과가 비어 있습니다.")

    if daily.duplicated(DAILY_KEYS).any():
        raise RuntimeError("DAILY 식별 키 중복")

    if markets.duplicated(MARKET_KEYS).any():
        raise RuntimeError("MARKET 식별 키 중복")

    year, mon = map(int, month.split("-"))

    last_day = calendar.monthrange(year, mon)[1]

    expected = {
        date(year, mon, d).isoformat()
        for d in range(1, last_day + 1)
    }

    if set(daily["date"]) != expected:
        raise RuntimeError("월별 수집 날짜 누락")

    if set(markets["date"]) != expected:
        raise RuntimeError("위판장별 수집 날짜 누락")

    a = daily.groupby("date").agg(
        kg=("kg", "sum"),
        amount=("amount", "sum"),
        count=("kg", "size")
    )

    b = markets.groupby("date").agg(
        kg=("kg", "sum"),
        amount=("amount", "sum"),
        count=("kg", "size")
    )

    b = b.reindex(a.index)

    # 페이지별 집계 반올림 오차 허용
    count = (a["count"] + b["count"]) * pages

    if (
        (a["kg"] - b["kg"]).abs()
        > count * 0.05 + 0.0001
    ).any():
        raise RuntimeError("위판량 집계 불일치")

    if (
        (a["amount"] - b["amount"]).abs()
        > count * 0.5 + 0.0001
    ).any():
        raise RuntimeError("위판금액 집계 불일치")


# 월 단위 데이터 교체
def merge_month(old, new, month, keys):

    keep = ~old["date"].str.startswith(month)

    merged = pd.concat(
        [old.loc[keep], new.astype(str)],
        ignore_index=True
    )

    if merged.duplicated(keys).any():
        raise RuntimeError("병합 후 식별 키 중복")

    return merged.sort_values(keys).reset_index(drop=True)


# 두 CSV 백업 및 저장
def save_files(daily, markets):

    timestamp = datetime.now(KST).strftime(
        "%Y%m%d_%H%M%S_%f"
    )

    backup = BACKUP_DIR / timestamp
    backup.mkdir(parents=True, exist_ok=False)

    shutil.copy2(
        DAILY_PATH, backup / DAILY_PATH.name
    )

    shutil.copy2(
        MARKET_PATH, backup / MARKET_PATH.name
    )

    daily_tmp = DAILY_PATH.with_suffix(".tmp")
    market_tmp = MARKET_PATH.with_suffix(".tmp")

    try:

        daily.to_csv(
            daily_tmp,
            index=False,
            encoding="utf-8-sig"
        )

        markets.to_csv(
            market_tmp,
            index=False,
            encoding="utf-8-sig"
        )

        daily_tmp.replace(DAILY_PATH)
        market_tmp.replace(MARKET_PATH)

    except Exception:

        shutil.copy2(
            backup / DAILY_PATH.name, DAILY_PATH
        )

        shutil.copy2(
            backup / MARKET_PATH.name, MARKET_PATH
        )

        raise

    finally:

        daily_tmp.unlink(missing_ok=True)
        market_tmp.unlink(missing_ok=True)

    logging.info("백업 폴더: %s", backup)


def update(dry_run=False, refresh_month=None):

    if not W.KEY:
        raise RuntimeError("공공데이터포털 인증키 없음")

    daily = pd.read_csv(
        DAILY_PATH, dtype=str, keep_default_na=False
    )

    markets = pd.read_csv(
        MARKET_PATH, dtype=str, keep_default_na=False
    )

    if list(daily.columns) != W.DAILY_F:
        raise RuntimeError("DAILY 컬럼 불일치")

    if list(markets.columns) != W.MARKET_F:
        raise RuntimeError("MARKET 컬럼 불일치")

    if daily.duplicated(DAILY_KEYS).any():
        raise RuntimeError("기존 DAILY 중복")

    if markets.duplicated(MARKET_KEYS).any():
        raise RuntimeError("기존 MARKET 중복")

    if set(daily["date"]) != set(markets["date"]):
        raise RuntimeError("기존 CSV 수집 날짜 불일치")

    daily_months = set(daily["date"].str[:7])
    market_months = set(markets["date"].str[:7])

    files = get_monthly_files()

    completed = daily_months & market_months

    jobs = sorted(set(files) - completed)

    if refresh_month:

        if refresh_month not in files:
            raise RuntimeError("요청한 월의 API가 없습니다.")

        jobs = sorted(set(jobs) | {refresh_month})

    logging.info("공개 월별 API: %d개", len(files))
    logging.info("최신 공개 월: %s", max(files))
    logging.info("기존 DAILY: %s행", f"{len(daily):,}")
    logging.info("기존 MARKET: %s행", f"{len(markets):,}")
    logging.info("기존 마지막 날짜: %s", daily["date"].max())
    logging.info("수집 대상 월: %s", jobs)

    if not jobs:

        logging.info("신규 월별 파일 없음")
        logging.info("기존 CSV 유지 · 정상 종료")

        return

    if dry_run:

        logging.info("테스트 모드: CSV 수정 없음")

        return

    for month in jobs:

        logging.info("%s 수집 시작", month)

        new_daily, new_market = collect_month(
            month, files[month]
        )

        merged_daily = merge_month(
            daily, new_daily, month, DAILY_KEYS
        )

        merged_market = merge_month(
            markets, new_market, month, MARKET_KEYS
        )

        save_files(merged_daily, merged_market)

        daily = merged_daily
        markets = merged_market

        logging.info(
            "%s 갱신 완료: DAILY %s행, MARKET %s행",
            month,
            f"{len(new_daily):,}",
            f"{len(new_market):,}"
        )

    logging.info("최종 DAILY: %s행", f"{len(daily):,}")
    logging.info("최종 MARKET: %s행", f"{len(markets):,}")
    logging.info("마지막 날짜: %s", daily["date"].max())
    logging.info("실제 데이터 API 호출: %d회", CALLS)
    logging.info("WIPAN 갱신 완료")


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--dry-run",
        action="store_true"
    )

    parser.add_argument(
        "--refresh-month",
        type=str
    )

    args = parser.parse_args()

    try:

        update(
            dry_run=args.dry_run,
            refresh_month=args.refresh_month
        )

    except Exception as exc:

        message = str(exc)

        if W.KEY:
            message = message.replace(W.KEY, "***")

        logging.error(
            "WIPAN 갱신 실패: %s", message
        )

        raise SystemExit(1)
