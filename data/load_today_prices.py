import argparse
import logging
import shutil
import subprocess
import sys
import tempfile

from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from db_config import get_connection
from log_config import setup_logging


BASE = Path(__file__).resolve().parent
RAW = BASE / "raw/kamis/kamis_bydate.csv"
STATE = BASE / "state"
TODAY_DIR = STATE / "today_prices"
KST = ZoneInfo("Asia/Seoul")

setup_logging("load_today_prices.log")


def validate_source_prices(result, raw):
    """전처리 결과의 가격과 단위가 당일 KAMIS 원본과 일치하는지 검사."""
    from preprocess import label_of

    source = raw.copy()

    for col in [
        "item_name", "kind_name", "rank", "unit", "cls"
    ]:
        source[col] = source[col].astype(str).str.strip()

    source["label"] = [
        label_of(k, u)
        for k, u in zip(
            source["kind_name"], source["unit"]
        )
    ]

    source["price_decimal"] = source["price"].map(Decimal)

    errors = []

    for r in result.itertuples(index=False):
        item = r.sid.split("|", 1)[0]

        candidates = source[
            (source["cls"] == r.market)
            & (source["date"] == r.date)
            & (source["item_name"] == item)
            & (source["rank"] == str(r.rank_used))
            & (
                (source["label"] == str(r.kind_used))
                | (
                    source["label"] + "/" + source["rank"]
                    == str(r.kind_used)
                )
            )
        ]

        units = set(candidates["unit"])

        if (
            units != {r.unit}
            or not candidates["price_decimal"].eq(
                Decimal(str(r.price))
            ).any()
        ):
            errors.append((
                r.sid,
                r.kind_used,
                r.rank_used,
                r.unit,
                sorted(units)
            ))

    if errors:
        logging.error("원본 가격·단위 불일치: %s", errors)
        raise RuntimeError("원본 가격·단위 검증 실패")

    logging.info(
        "KAMIS 원본 가격·단위 검증 성공: %d개",
        len(result)
    )


def preprocess_today(today):

    today_file = TODAY_DIR / f"kamis_{today}.csv"

    if not today_file.exists():
        logging.info("당일 수집 파일 없음: %s", today)
        return pd.DataFrame()

    old = pd.read_csv(RAW, dtype=str)
    new = pd.read_csv(today_file, dtype=str)

    if list(old.columns) != list(new.columns):
        raise RuntimeError("KAMIS 컬럼 불일치")

    if new.empty:
        return pd.DataFrame()

    if not new["date"].eq(today).all():
        raise RuntimeError("당일 데이터 날짜 불일치")

    if not new["req_date"].eq(today).all():
        raise RuntimeError("API 요청 날짜 불일치")

    if not new["cls"].eq("도매").all():
        raise RuntimeError("도매가격 구분 오류")

    if not new["category"].isin([
        "식량작물", "채소류", "특용작물", "과일류"
    ]).all():
        raise RuntimeError("농산물 부류 오류")

    old_dates = pd.to_datetime(
        old["date"], errors="raise"
    )

    if old_dates.isna().any():
        raise RuntimeError("기존 원본 날짜 누락")

    # 오늘 이후 데이터가 전처리에 영향을 주지 않도록 제한
    old = old.loc[
        old_dates < pd.Timestamp(today)
    ].copy()

    if old.empty:
        raise RuntimeError("기존 KAMIS 원본 없음")

    latest = pd.to_datetime(old["date"]).max()
    gap = (pd.Timestamp(today) - latest).days

    logging.info(
        "기존 원본 최신 날짜: %s (%d일 차이)",
        latest.date(), gap
    )

    if gap > 7:
        raise RuntimeError("기존 KAMIS 원본 최신성 검증 실패")

    merged = pd.concat(
        [old, new],
        ignore_index=True
    )

    logging.info("기존 원본: %d행", len(old))
    logging.info("당일 원본: %d행", len(new))

    STATE.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(
        prefix="today_preprocess_",
        dir=STATE
    ) as tmp:

        work = Path(tmp)
        work_data = work / "data"
        clean = work_data / "clean"

        clean.mkdir(parents=True)

        merged.to_csv(
            work_data / "kamis_bydate.csv",
            index=False,
            encoding="utf-8-sig"
        )

        shutil.copy2(
            BASE / "preprocess.py",
            work / "preprocess.py"
        )

        subprocess.run(
            [
                sys.executable,
                "-c",
                "import preprocess; preprocess.p_kamis()"
            ],
            cwd=work,
            check=True
        )

        s = pd.read_csv(clean / "series.csv")
        p = pd.read_csv(
            clean / "price_daily.csv",
            dtype={"price": str}
        )

        result = p.merge(
            s[[
                "series_id", "market", "group",
                "category", "sid"
            ]],
            on="series_id",
            validate="many_to_one"
        )

        result = result[
            (result["date"] == today)
            & (result["market"] == "도매")
            & (result["group"] == "농산")
        ].copy()

    if result.duplicated(
        ["market", "sid", "date"]
    ).any():
        raise RuntimeError("당일 시계열 중복")

    logging.info(
        "당일 전처리 결과: %d개 시계열",
        len(result)
    )

    validate_source_prices(result, new)

    return result


def load_today(result, today, dry_run=False):

    if result.empty:
        logging.info("적재할 당일 가격 없음")
        return

    sql = """
        INSERT INTO price_today (
            series_id, date, price,
            unit, kind_used, rank_used
        )
        VALUES (%s, %s, %s, %s, %s, %s)

        ON CONFLICT (series_id, date)
        DO UPDATE SET
            price = EXCLUDED.price,
            unit = EXCLUDED.unit,
            kind_used = EXCLUDED.kind_used,
            rank_used = EXCLUDED.rank_used,
            collected_at = now()

        WHERE (
            price_today.price,
            price_today.unit,
            price_today.kind_used,
            price_today.rank_used
        ) IS DISTINCT FROM (
            EXCLUDED.price,
            EXCLUDED.unit,
            EXCLUDED.kind_used,
            EXCLUDED.rank_used
        )
    """

    with get_connection() as conn:

        conn.autocommit = False

        with conn.cursor() as cur:

            cur.execute(
                "LOCK TABLE series IN SHARE MODE"
            )

            cur.execute("""
                SELECT series_id, market, sid, unit
                FROM series
                WHERE market = '도매'
            """)

            db = {
                (market, sid): (series_id, unit)
                for series_id, market, sid, unit
                in cur.fetchall()
            }

            records = []
            unmatched = []
            unit_mismatch = []

            for r in result.itertuples(index=False):

                key = (r.market, r.sid)

                if key not in db:
                    unmatched.append(r.sid)
                    continue

                series_id, db_unit = db[key]

                if r.unit != db_unit:
                    unit_mismatch.append(
                        (r.sid, r.unit, db_unit)
                    )
                    continue

                price = Decimal(str(r.price))

                if not price.is_finite() or price <= 0:
                    raise RuntimeError("가격 유효성 오류")

                price = price.quantize(Decimal("0.01"))

                if price <= 0 or price >= Decimal("10000000000"):
                    raise RuntimeError("가격 저장 범위 오류")

                records.append((
                    series_id,
                    today,
                    price,
                    r.unit,
                    None if pd.isna(r.kind_used)
                    else str(r.kind_used),
                    None if pd.isna(r.rank_used)
                    else str(r.rank_used)
                ))

            logging.info("매핑 성공: %d개", len(records))
            logging.info("매핑 실패: %d개", len(unmatched))
            logging.info(
                "단위 불일치: %d개",
                len(unit_mismatch)
            )

            if unmatched:
                logging.warning(
                    "미등록 시계열 제외: %s", unmatched
                )

            if unit_mismatch:
                logging.error(
                    "단위 불일치 목록: %s",
                    unit_mismatch
                )

            if unit_mismatch:
                raise RuntimeError("시계열 매핑 검증 실패")

            if len(records) + len(unmatched) != len(result):
                raise RuntimeError("적재 건수 불일치")

            if not records:
                raise RuntimeError("적재 가능한 시계열 없음")

            if dry_run:
                conn.rollback()
                logging.info(
                    "테스트 모드: DB 변경 없음"
                )
                return

            changed = 0

            for record in records:
                cur.execute(sql, record)
                changed += cur.rowcount

            cur.execute("""
                SELECT COUNT(*)
                FROM price_today
                WHERE date = %s
            """, (today,))

            total = cur.fetchone()[0]

            if total < len(records):
                raise RuntimeError("최종 적재 건수 오류")

        conn.commit()

    logging.info("신규 및 변경 행: %d개", changed)
    logging.info("변경 없는 행: %d개", len(records) - changed)
    logging.info("당일 DB 저장 행: %d개", total)
    if unmatched:
        logging.warning(
            "당일 가격 부분 적재 완료: %d/%d개",
            len(records), len(result)
        )
    else:
        logging.info("당일 가격 DB 적재 완료")

    return len(records)


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--dry-run",
        action="store_true"
    )

    args = parser.parse_args()

    today = datetime.now(KST).date().isoformat()

    logging.info("당일 가격 적재 시작: %s", today)

    result = preprocess_today(today)

    if datetime.now(KST).date().isoformat() != today:
        raise RuntimeError("실행 중 날짜 변경")

    loaded = load_today(result, today, args.dry_run)

    if args.dry_run or not loaded:
        return

    raw = pd.read_csv(
        TODAY_DIR / f"kamis_{today}.csv",
        dtype=str
    )

    expected = {
        "식량작물", "채소류",
        "특용작물", "과일류"
    }

    prices = pd.to_numeric(raw["price"], errors="raise")
    valid = raw.loc[
        raw["date"].eq(today)
        & raw["cls"].eq("도매")
        & prices.gt(0)
    ]

    if (
        set(valid["category"]) == expected
        and set(result["category"]) == expected
        and loaded == len(result)
        and datetime.now(KST).date().isoformat() == today
    ):
        done = TODAY_DIR / f"{today}.done"
        temp = done.with_suffix(".tmp")
        temp.write_text(
            f"date={today}\n"
            f"raw_rows={len(valid)}\n"
            f"loaded_rows={loaded}\n",
            encoding="utf-8"
        )
        temp.replace(done)
        logging.info("당일 수집 완료 기록 생성: %s", done)
    else:
        logging.info("수집 완료 조건 미충족: 다음 회차 재시도")


if __name__ == "__main__":

    try:
        main()

    except Exception as exc:
        logging.error(
            "당일 가격 적재 실패: %s",
            type(exc).__name__
        )
        raise SystemExit(1)
