import argparse
import logging
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import collect_kamis as K
import collect_bydate as B
from log_config import setup_logging


BASE = Path(__file__).resolve().parent
OUTPUT_DIR = BASE / "state" / "today_prices"
KST = ZoneInfo("Asia/Seoul")

CLS = "02"
CATEGORIES = ("100", "200", "300", "400")

KEYS = [
    "date",
    "cls",
    "category",
    "item_code",
    "kind_code",
    "rank_code",
    "unit"
]

setup_logging("today_prices.log")


def fetch_category(category, today):

    for attempt in range(6):
        rows, rc, first = B.fetch(
            CLS, category, today
        )

        if rc != "unknown":
            break

        if attempt < 5:
            wait = min(5 * (2 ** attempt), 60)

            logging.warning(
                "API 재시도: %s, %d/5, %d초 대기",
                category, attempt + 1, wait
            )

            time.sleep(wait)

    if rc not in ("000", "001"):
        raise RuntimeError(
            f"API 응답 오류: {category}, code={rc}"
        )

    if rc == "001":
        return []

    if first is None or first > today:
        raise RuntimeError(
            f"API 날짜 오류: {category}"
        )

    return rows


def update(dry_run=False):

    today = datetime.now(KST).date()

    logging.info("당일 농산물 도매가격 수집 시작")
    logging.info("수집 대상 날짜: %s", today)

    if not K.KEY or not K.CID:
        raise RuntimeError("KAMIS 인증 정보 누락")

    collected = []

    for category in CATEGORIES:

        rows = fetch_category(category, today)
        collected.extend(rows)

        logging.info(
            "%s: API 응답 %d행",
            K.CATEGORIES[category],
            len(rows)
        )

        time.sleep(2)

    if not collected:
        logging.info("수집 가능한 가격 없음")
        return

    df = pd.DataFrame(
        collected, columns=B.FIELDS
    ).astype("string")

    dates = pd.to_datetime(
        df["date"], errors="raise"
    )

    if dates.isna().any():
        raise RuntimeError("가격 날짜 누락")

    if (dates.dt.date > today).any():
        raise RuntimeError("미래 날짜 데이터 발견")

    # 오늘 실제 가격만 선택
    df = df.loc[
        dates.dt.date == today
    ].copy()

    if df.empty:
        logging.info("당일 실제 가격 미공개")
        return

    if not df["cls"].eq(K.CLS[CLS]).all():
        raise RuntimeError("도매가격 구분 오류")

    allowed = [
        K.CATEGORIES[c] for c in CATEGORIES
    ]

    if not df["category"].isin(allowed).all():
        raise RuntimeError("농산물 부류 오류")

    if df[KEYS].isna().any().any():
        raise RuntimeError("가격 식별 키 누락")

    prices = pd.to_numeric(
        df["price"], errors="raise"
    )

    if prices.isna().any() or not np.isfinite(prices).all():
        raise RuntimeError("유효하지 않은 가격")

    if (prices < 0).any():
        raise RuntimeError("음수 가격 발견")

    df = df.loc[prices > 0].copy()

    df = df.drop_duplicates(subset=B.FIELDS)

    if df.duplicated(subset=KEYS).any():
        raise RuntimeError("가격 식별 키 충돌")

    df = df.sort_values(KEYS).reset_index(drop=True)

    logging.info("당일 실제 가격: %d행", len(df))

    for category, count in (
        df.groupby("category").size().items()
    ):
        logging.info("%s: %d행", category, count)

    if df.empty:
        logging.info("유효한 당일 가격 없음")
        return

    print(
        df[
            ["date", "item_name", "kind_name",
             "rank", "unit", "price"]
        ].head(15).to_string(index=False)
    )

    if dry_run:
        logging.info("테스트 모드: CSV 저장 없음")
        return

    OUTPUT_DIR.mkdir(
        parents=True, exist_ok=True
    )

    output = OUTPUT_DIR / f"kamis_{today}.csv"
    temp = output.with_suffix(".tmp")

    # 실행 도중 날짜가 바뀌면 저장하지 않음
    if datetime.now(KST).date() != today:
        raise RuntimeError("수집 중 날짜 변경")

    if not df["req_date"].eq(today.isoformat()).all():
        raise RuntimeError("API 요청 날짜 불일치")

    # 부분 응답으로 기존 당일 가격이 사라지지 않도록 병합
    if output.exists():
        previous = pd.read_csv(output, dtype="string")

        if list(previous.columns) != list(df.columns):
            raise RuntimeError("기존 당일 CSV 컬럼 불일치")

        if not previous["date"].eq(today.isoformat()).all():
            raise RuntimeError("기존 당일 CSV 날짜 불일치")

        if not previous["req_date"].eq(today.isoformat()).all():
            raise RuntimeError("기존 API 요청 날짜 불일치")

        if previous[KEYS].isna().any().any():
            raise RuntimeError("기존 가격 식별 키 누락")

        if previous.duplicated(KEYS).any():
            raise RuntimeError("기존 당일 CSV 중복")

        before = len(previous)

        df = pd.concat(
            [previous, df],
            ignore_index=True
        )

        df = df.drop_duplicates(
            subset=KEYS,
            keep="last"
        )

        df = df.sort_values(KEYS).reset_index(drop=True)

        if len(df) < before:
            raise RuntimeError("기존 당일 가격 누락")

        logging.info(
            "당일 가격 병합: 기존 %d행 → 최종 %d행",
            before, len(df)
        )

    df.to_csv(
        temp,
        index=False,
        encoding="utf-8-sig"
    )

    temp.replace(output)

    logging.info("저장 파일: %s", output)
    logging.info("당일 가격 수집 완료")


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--dry-run",
        action="store_true"
    )

    args = parser.parse_args()

    try:
        update(dry_run=args.dry_run)

    except Exception as exc:
        logging.error(
            "당일 가격 수집 실패: %s",
            type(exc).__name__
        )
        raise SystemExit(1)
