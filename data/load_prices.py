from sync_guard import check_missing_rows
import time
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP

import numpy as np
import pandas as pd

from db_config import get_connection


BASE_DIR = Path(__file__).resolve().parent

TRAIN_PATH = (
    BASE_DIR / "processed" / "daily" / "train_daily.csv"
)

CATEGORIES = [
    "식량작물",
    "채소류",
    "특용작물",
    "과일류"
]

SOURCE_COLUMNS = [
    "date",
    "sid",
    "category",
    "unit",
    "price",
    "w_price_raw",
    "kind_used"
]

DB_COLUMNS = [
    "item_id",
    "price_date",
    "retail_price",
    "wholesale_price",
    "kind_used"
]


def prepare_data():

    df = pd.read_csv(
        TRAIN_PATH,
        usecols=SOURCE_COLUMNS,
        dtype=str,
        low_memory=False
    )

    # 농산물만 선택
    df = df[df["category"].isin(CATEGORIES)].copy()

    if df.empty:
        raise ValueError("농산물 가격 데이터가 없습니다.")

    print(f"[PRICE] 원본 가격 데이터: {len(df):,}행")

    # 필수 컬럼 검증
    required = [
        "date",
        "sid",
        "category",
        "unit",
        "price",
        "kind_used"
    ]

    if df[required].isna().any().any():
        raise ValueError("필수 가격 데이터 결측치 발견")

    for col in required:
        if df[col].str.strip().eq("").any():
            raise ValueError(f"빈 문자열 발견: {col}")

    # 날짜 변환
    df["date"] = pd.to_datetime(
        df["date"],
        format="%Y-%m-%d",
        errors="raise"
    ).dt.date

    # SID + 날짜 중복 검증
    if df.duplicated(["sid", "date"]).any():
        raise ValueError("SID + 날짜 중복 발견")

    # 가격 숫자 변환
    for col in ["price", "w_price_raw"]:

        df[col] = pd.to_numeric(
            df[col],
            errors="raise"
        )

        values = df[col].dropna()

        if not np.isfinite(values).all():
            raise ValueError(f"비정상 숫자 발견: {col}")

        if (values <= 0).any():
            raise ValueError(f"0원 또는 음수 가격 발견: {col}")

    # 소매 가격 검증
    if df["price"].isna().any():
        raise ValueError("소매 가격 결측치 발견")

    if (df["price"] % 1 != 0).any():
        raise ValueError("소매 가격에 소수점 발견")

    if (df["price"] > 2147483647).any():
        raise ValueError("INTEGER 범위 초과")

    df["price"] = df["price"].astype("int64")

    # 도매 가격 NUMERIC(12,1) 변환
    def convert_wholesale(value):

        if pd.isna(value):
            return None

        result = Decimal(str(value)).quantize(
            Decimal("0.1"),
            rounding=ROUND_HALF_UP
        )

        if result > Decimal("99999999999.9"):
            raise ValueError("도매 가격 자료형 범위 초과")

        if result <= 0:
            raise ValueError("도매 가격 반올림 결과 0원")

        return result

    df["w_price_raw"] = df["w_price_raw"].map(
        convert_wholesale
    )

    # 품종명 문자열 길이 검증
    if df["kind_used"].str.len().gt(50).any():
        raise ValueError("kind_used 문자열 길이 초과")

    df = df.rename(columns={
        "date": "price_date",
        "price": "retail_price",
        "w_price_raw": "wholesale_price"
    })

    print(f"[PRICE] 고유 SID: {df['sid'].nunique()}개")

    print(
        f"[PRICE] 날짜 범위: "
        f"{df['price_date'].min()} ~ "
        f"{df['price_date'].max()}"
    )

    print(
        f"[PRICE] 도매 가격 결측치: "
        f"{df['wholesale_price'].isna().sum():,}행"
    )

    print("[PRICE] 데이터 검증 완료")

    return df


def load_data(df):

    with get_connection() as conn:
        with conn.cursor() as cur:

            # DB 품목 정보 조회
            cur.execute("""
                SELECT id, sid, category, unit
                FROM item
            """)

            items = pd.DataFrame(
                cur.fetchall(),
                columns=[
                    "item_id",
                    "sid",
                    "category",
                    "unit"
                ]
            )

            # SID, 부류, 단위 기준 연결
            result = df.merge(
                items,
                on=["sid", "category", "unit"],
                how="left",
                validate="many_to_one"
            )

            missing = result[result["item_id"].isna()]

            if not missing.empty:
                raise ValueError(
                    "DB 품목 연결 실패:\n"
                    + missing[
                        ["sid", "category", "unit"]
                    ].drop_duplicates().to_string(index=False)
                )

            result["item_id"] = (
                result["item_id"].astype("int64")
            )

            if result.duplicated(
                ["item_id", "price_date"]
            ).any():
                raise ValueError("DB 복합 기본키 중복 발견")

            print(
                f"[PRICE] DB 품목 연결 성공: "
                f"{len(result):,}행"
            )

            result = result[DB_COLUMNS].sort_values(
                ["item_id", "price_date"]
            )

            # 임시 테이블 생성
            cur.execute("""
                CREATE TEMP TABLE staging_price (
                    item_id BIGINT NOT NULL,
                    price_date DATE NOT NULL,
                    retail_price INTEGER,
                    wholesale_price NUMERIC(12,1),
                    kind_used VARCHAR(50),
                    PRIMARY KEY (item_id, price_date)
                )
                ON COMMIT DROP
            """)

            # COPY 대량 적재
            with cur.copy("""
                COPY staging_price (
                    item_id,
                    price_date,
                    retail_price,
                    wholesale_price,
                    kind_used
                )
                FROM STDIN
            """) as copy:

                for row in result.itertuples(
                    index=False,
                    name=None
                ):

                    values = tuple(
                        None if pd.isna(value) else value
                        for value in row
                    )

                    copy.write_row(values)

            print("[PRICE] 임시 테이블 COPY 완료")

            check_missing_rows(cur, "price_daily")
            # 신규 데이터 삽입 및 변경 데이터 갱신
            cur.execute("""
                INSERT INTO price_daily (
                    item_id,
                    price_date,
                    retail_price,
                    wholesale_price,
                    kind_used
                )
                SELECT
                    item_id,
                    price_date,
                    retail_price,
                    wholesale_price,
                    kind_used
                FROM staging_price

                ON CONFLICT (item_id, price_date)
                DO UPDATE SET
                    retail_price = EXCLUDED.retail_price,
                    wholesale_price = EXCLUDED.wholesale_price,
                    kind_used = EXCLUDED.kind_used

                WHERE (
                    price_daily.retail_price,
                    price_daily.wholesale_price,
                    price_daily.kind_used
                )
                IS DISTINCT FROM (
                    EXCLUDED.retail_price,
                    EXCLUDED.wholesale_price,
                    EXCLUDED.kind_used
                )
            """)

            changed = cur.rowcount

            # 적재 결과 검증
            cur.execute("""
                SELECT
                    COUNT(*),
                    MIN(price_date),
                    MAX(price_date),
                    COUNT(DISTINCT item_id),
                    COUNT(*) FILTER (
                        WHERE retail_price IS NULL
                    ),
                    COUNT(*) FILTER (
                        WHERE wholesale_price IS NULL
                    )
                FROM price_daily
            """)

            (
                total,
                min_date,
                max_date,
                item_count,
                retail_null,
                wholesale_null
            ) = cur.fetchone()

    print(f"[PRICE] 신규 삽입 및 변경: {changed:,}행")
    print(f"[PRICE] DB 전체 가격 데이터: {total:,}행")
    print(f"[PRICE] DB 날짜 범위: {min_date} ~ {max_date}")
    print(f"[PRICE] DB 시계열 수: {item_count}개")
    print(f"[PRICE] 소매 가격 NULL: {retail_null:,}행")
    print(f"[PRICE] 도매 가격 NULL: {wholesale_null:,}행")


def main():

    start = time.perf_counter()

    print("=" * 50)
    print("농산물 소매·도매 가격 PostgreSQL 적재 시작")
    print("=" * 50)

    df = prepare_data()
    load_data(df)

    elapsed = time.perf_counter() - start

    print(f"[PRICE] 적재 성공 ({elapsed:.2f}초)")


if __name__ == "__main__":
    main()
