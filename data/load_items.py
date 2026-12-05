
import time
from pathlib import Path

import pandas as pd
from db_config import get_connection


BASE_DIR = Path(__file__).resolve().parent

TRAIN_PATH = (
    BASE_DIR / "processed" / "daily" / "train_daily.csv"
)

KAMIS_PATH = (
    BASE_DIR / "raw" / "kamis" / "kamis_bydate.csv"
)

CATEGORIES = [
    "식량작물",
    "채소류",
    "특용작물",
    "과일류"
]

ITEM_COLUMNS = [
    "sid",
    "item_name",
    "series",
    "category",
    "unit"
]

DB_COLUMNS = ITEM_COLUMNS + ["kamis_item_code"]

MAX_LENGTHS = {
    "sid": 100,
    "item_name": 50,
    "series": 50,
    "category": 20,
    "unit": 30,
    "kamis_item_code": 10
}


def prepare_data():

    # 기존 학습 데이터에서 농산물 품목 추출
    train = pd.read_csv(
        TRAIN_PATH,
        usecols=ITEM_COLUMNS,
        dtype=str,
        low_memory=False
    )

    items = train.loc[
        train["category"].isin(CATEGORIES),
        ITEM_COLUMNS
    ].drop_duplicates()

    if items.empty:
        raise ValueError("농산물 품목 데이터가 없습니다.")

    if items.isna().any().any():
        raise ValueError("품목 마스터 결측치 발견")

    if items.duplicated("sid").any():
        raise ValueError("SID 중복 발견")

    # KAMIS 원본에서 소매 품목코드 추출
    kamis = pd.read_csv(
        KAMIS_PATH,
        usecols=[
            "cls",
            "category",
            "item_name",
            "item_code"
        ],
        dtype=str,
        low_memory=False
    )

    kamis = kamis[
        kamis["category"].isin(CATEGORIES)
        & (kamis["cls"] == "소매")
    ]

    codes = kamis[
        ["category", "item_name", "item_code"]
    ].drop_duplicates()

    if codes.isna().any().any():
        raise ValueError("KAMIS 매핑 정보 결측치 발견")

    counts = codes.groupby(
        ["category", "item_name"]
    )["item_code"].nunique()

    conflicts = counts[counts > 1]

    if not conflicts.empty:
        raise ValueError(
            f"품목코드 충돌:\n{conflicts}"
        )

    # 품목 마스터와 KAMIS 품목코드 연결
    df = items.merge(
        codes,
        on=["category", "item_name"],
        how="left",
        validate="many_to_one"
    )

    df = df.rename(
        columns={"item_code": "kamis_item_code"}
    )

    missing = df[df["kamis_item_code"].isna()]

    if not missing.empty:
        raise ValueError(
            f"품목코드 매핑 실패:\n{missing}"
        )

    # 빈 문자열 및 DB 컬럼 길이 검증
    for col, max_length in MAX_LENGTHS.items():

        if df[col].str.strip().eq("").any():
            raise ValueError(f"빈 문자열 발견: {col}")

        if df[col].str.len().gt(max_length).any():
            raise ValueError(f"문자열 길이 초과: {col}")

    # SID 구조 검증
    expected_sid = df["item_name"] + "|" + df["series"]

    if not df["sid"].eq(expected_sid).all():
        raise ValueError("SID 구조 불일치")

    df = df[DB_COLUMNS].sort_values(
        ["category", "item_name", "series"]
    ).reset_index(drop=True)

    print(f"[ITEM] 전체 시계열: {len(df):,}개")
    print(
        f"[ITEM] 고유 품목: "
        f"{df['item_name'].nunique():,}개"
    )
    print("[ITEM] KAMIS 품목코드 매핑 완료")

    print("\n[ITEM] 부류별 시계열")
    print(df.groupby("category")["sid"].nunique())

    return df


def load_data(df):

    columns = ", ".join(DB_COLUMNS)

    value_columns = DB_COLUMNS[1:]

    update_clause = ", ".join(
        f"{col} = EXCLUDED.{col}"
        for col in value_columns
    )

    old_values = ", ".join(
        f"item.{col}"
        for col in value_columns
    )

    new_values = ", ".join(
        f"EXCLUDED.{col}"
        for col in value_columns
    )

    with get_connection() as conn:
        with conn.cursor() as cur:

            # 임시 테이블 생성
            cur.execute("""
                CREATE TEMP TABLE staging_item (
                    sid VARCHAR(100) PRIMARY KEY,
                    item_name VARCHAR(50) NOT NULL,
                    series VARCHAR(50) NOT NULL,
                    category VARCHAR(20) NOT NULL,
                    unit VARCHAR(30),
                    kamis_item_code VARCHAR(10)
                )
                ON COMMIT DROP
            """)

            # COPY 대량 적재
            with cur.copy(
                f"COPY staging_item ({columns}) FROM STDIN"
            ) as copy:

                for row in df.itertuples(
                    index=False, name=None
                ):
                    copy.write_row(row)

            print("[ITEM] 임시 테이블 COPY 완료")

            # SID 기준 UPSERT
            cur.execute(f"""
                INSERT INTO item ({columns})
                SELECT {columns}
                FROM staging_item

                ON CONFLICT (sid)
                DO UPDATE SET {update_clause}

                WHERE ({old_values})
                IS DISTINCT FROM ({new_values})
            """)

            changed = cur.rowcount

            cur.execute("""
                SELECT COUNT(*)
                FROM item
            """)

            total = cur.fetchone()[0]

            cur.execute("""
                SELECT category, COUNT(*)
                FROM item
                GROUP BY category
                ORDER BY category
            """)

            category_counts = cur.fetchall()

    print(f"\n[ITEM] 신규 삽입 및 변경: {changed:,}행")
    print(f"[ITEM] DB 전체 시계열: {total:,}개")

    for category, count in category_counts:
        print(f"  - {category}: {count}개")


def main():

    start = time.perf_counter()

    print("=" * 50)
    print("농산물 품목 마스터 PostgreSQL 적재 시작")
    print("=" * 50)

    df = prepare_data()
    load_data(df)

    elapsed = time.perf_counter() - start

    print(f"[ITEM] 적재 성공 ({elapsed:.2f}초)")


if __name__ == "__main__":
    main()
