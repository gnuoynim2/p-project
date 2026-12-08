from agriculture_config import AGRICULTURE_LCLS
from sync_guard import check_missing_rows
import time
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP

import pandas as pd
from db_config import get_connection


BASE_DIR = Path(__file__).resolve().parent

ITEMS_PATH = (
    BASE_DIR / "raw" / "katsale" / "katsale_items.csv"
)

CATEGORIES = [
    "식량작물",
    "채소류",
    "특용작물",
    "과일류"
]

DB_COLUMNS = [
    "series_id",
    "trade_date",
    "volume_kg",
    "amount_won"
]


def get_mappings(cur):

    cur.execute("""
        SELECT
            s.series_id,
            s.sid,
            m.market_mcls,
            m.scls_keywords
        FROM series s
        JOIN series_market_map m
            ON s.series_id = m.series_id
        WHERE s.market = '도매'
          AND s."group" = '농산'
          AND m.market_mcls IS NOT NULL
        ORDER BY s.series_id
    """)

    mappings = pd.DataFrame(
        cur.fetchall(),
        columns=[
            "series_id",
            "sid",
            "market_mcls",
            "scls_keywords"
        ]
    )

    if mappings.empty:
        raise ValueError("유효한 품목 매핑이 없습니다.")

    print(
        f"[TRADE] 활용 대상 시계열: "
        f"{len(mappings)}개"
    )

    print(
        f"[TRADE] 고유 중분류: "
        f"{mappings['market_mcls'].nunique()}개"
    )

    return mappings


def read_source(mappings):

    df = pd.read_csv(
        BASE_DIR / "data" / "clean" / "katsale_daily.csv",
        dtype=str,
        keep_default_na=False
    )

    print(f"[TRADE] 전체 전처리 데이터: {len(df):,}행")

    df = df[
        df["lcls"].isin(AGRICULTURE_LCLS)
        & df["mcls"].isin(mappings["market_mcls"])
    ].copy()

    if df.empty:
        raise ValueError("거래량 데이터 없음")

    keys = ["date", "lcls", "mcls", "scls"]

    if df.duplicated(keys).any():
        raise ValueError("전처리 데이터 중복 발견")

    if df.groupby("mcls")["lcls"].nunique().gt(1).any():
        raise ValueError("중분류 이름 충돌 발견")

    df["date"] = pd.to_datetime(
        df["date"],
        format="%Y-%m-%d",
        errors="raise"
    ).dt.date

    df = df.rename(columns={"qty_kg": "qty"})

    for col in ["qty", "amount"]:
        df[col] = df[col].map(Decimal)

        if not df[col].map(lambda v: v.is_finite()).all():
            raise ValueError(f"비정상 숫자: {col}")

    if not df["amount"].map(
        lambda v: v == v.to_integral_value()
    ).all():
        raise ValueError("거래금액 소수점 발견")

    print(f"[TRADE] 적재 후보: {len(df):,}행")

    return df


def prepare_data(df, mappings):

    results = []
    unmatched = []

    groups = {
        name: group
        for name, group in df.groupby("mcls")
    }

    for m in mappings.itertuples(index=False):

        x = groups.get(m.market_mcls)

        if x is None:
            unmatched.append(m.sid)
            continue

        # 기존 AI 전처리의 소분류 필터링 규칙
        if pd.notna(m.scls_keywords) and m.scls_keywords:

            keywords = m.scls_keywords.split("|")

            mask = x["scls"].map(
                lambda value: any(
                    value.strip() == ""
                    if keyword == "(빈칸)"
                    else keyword in value
                    for keyword in keywords
                )
            )

            x = x[mask]

        if x.empty:
            unmatched.append(m.sid)
            continue

        # 실제 거래 기록이 있는 날짜만 집계
        daily = (
            x.groupby("date", as_index=False)
            [["qty", "amount"]]
            .sum()
        )

        daily["series_id"] = int(m.series_id)

        daily = daily.rename(columns={
            "date": "trade_date",
            "qty": "volume_kg",
            "amount": "amount_won"
        })

        results.append(daily[DB_COLUMNS])

        print(
            f"[TRADE] {m.sid}: "
            f"{len(daily):,}일"
        )

    if unmatched:
        print(
            "[TRADE] 실제 거래 기록 없음: "
            + ", ".join(unmatched)
        )

    if not results:
        raise ValueError("적재 가능한 거래량이 없습니다.")

    result = pd.concat(
        results,
        ignore_index=True
    )

    if result.duplicated(
        ["series_id", "trade_date"]
    ).any():
        raise ValueError("DB 복합 기본키 중복 발견")

    # PostgreSQL NUMERIC(14,2)
    def convert_volume(value):

        value = value.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        if abs(value) > Decimal("999999999999.99"):
            raise ValueError("거래량 자료형 범위 초과")

        return value

    # PostgreSQL BIGINT
    def convert_amount(value):

        value = int(value)

        if not -(2 ** 63) <= value <= 2 ** 63 - 1:
            raise ValueError("거래금액 BIGINT 범위 초과")

        return value

    result["volume_kg"] = result["volume_kg"].map(
        convert_volume
    )

    result["amount_won"] = result["amount_won"].map(
        convert_amount
    )

    result = result.sort_values(
        ["series_id", "trade_date"]
    )

    print(
        f"[TRADE] 최종 적재 대상: "
        f"{len(result):,}행"
    )

    print(
        f"[TRADE] 연결 성공 시계열: "
        f"{result['series_id'].nunique()}개"
    )

    print(
        f"[TRADE] 날짜 범위: "
        f"{result['trade_date'].min()} ~ "
        f"{result['trade_date'].max()}"
    )

    return result


def load_data(cur, result):

    cur.execute("""
        CREATE TEMP TABLE staging_trade_item (
            series_id BIGINT NOT NULL,
            trade_date DATE NOT NULL,
            volume_kg NUMERIC(14,2) NOT NULL,
            amount_won BIGINT NOT NULL,
            PRIMARY KEY (series_id, trade_date)
        )
        ON COMMIT DROP
    """)

    with cur.copy("""
        COPY staging_trade_item (
            series_id,
            trade_date,
            volume_kg,
            amount_won
        )
        FROM STDIN
    """) as copy:

        for row in result.itertuples(
            index=False,
            name=None
        ):
            copy.write_row(row)

    print("[TRADE] 임시 테이블 COPY 완료")
    cur.execute("ANALYZE staging_trade_item")

    cur.execute("SET LOCAL lock_timeout = '10s'")
    cur.execute("SET LOCAL statement_timeout = '300s'")

    check_missing_rows(cur, "trade_item_daily")
    cur.execute("""
        INSERT INTO trade_item_daily (
            series_id,
            trade_date,
            volume_kg,
            amount_won
        )
        SELECT
            series_id,
            trade_date,
            volume_kg,
            amount_won
        FROM staging_trade_item

        ON CONFLICT (series_id, trade_date)
        DO UPDATE SET
            volume_kg = EXCLUDED.volume_kg,
            amount_won = EXCLUDED.amount_won

        WHERE (
            trade_item_daily.volume_kg,
            trade_item_daily.amount_won
        )
        IS DISTINCT FROM (
            EXCLUDED.volume_kg,
            EXCLUDED.amount_won
        )
    """)

    changed = cur.rowcount

    cur.execute("""
        SELECT
            COUNT(*),
            COUNT(DISTINCT series_id),
            MIN(trade_date),
            MAX(trade_date),
            COUNT(*) FILTER (
                WHERE volume_kg < 0
            ),
            COUNT(*) FILTER (
                WHERE amount_won < 0
            )
        FROM trade_item_daily
    """)

    return changed, cur.fetchone()


def main():

    start = time.perf_counter()

    print("=" * 50)
    print("가락시장 시계열별 거래량 PostgreSQL 적재")
    print("=" * 50)

    with get_connection() as conn:
        with conn.cursor() as cur:

            cur.execute("SELECT current_database()")

            if cur.fetchone()[0] != "gallae_v3":
                raise RuntimeError("허용되지 않은 DB")

            mappings = get_mappings(cur)

            df = read_source(mappings)

            result = prepare_data(df, mappings)

            changed, stats = load_data(cur, result)

    total, series, first, last, neg_qty, neg_amount = stats

    print(f"[TRADE] 신규 삽입 및 변경: {changed:,}행")
    print(f"[TRADE] DB 전체 데이터: {total:,}행")
    print(f"[TRADE] DB 시계열: {series}개")
    print(f"[TRADE] DB 날짜 범위: {first} ~ {last}")
    print(f"[TRADE] DB 음수 거래량: {neg_qty:,}행")
    print(f"[TRADE] DB 음수 거래금액: {neg_amount:,}행")

    elapsed = time.perf_counter() - start

    print(f"[TRADE] 적재 성공 ({elapsed:.2f}초)")


if __name__ == "__main__":
    main()
