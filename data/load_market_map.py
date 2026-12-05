from sync_guard import check_missing_rows
import time
from pathlib import Path

import pandas as pd
from db_config import get_connection


BASE_DIR = Path(__file__).resolve().parent
MAP_PATH = BASE_DIR / "processed" / "item_map_used.csv"

CATEGORIES = [
    "식량작물",
    "채소류",
    "특용작물",
    "과일류"
]

SOURCE_COLUMNS = [
    "item_name",
    "series",
    "category",
    "mcls",
    "scls_keywords",
    "how"
]

DB_COLUMNS = [
    "item_id",
    "market_mcls",
    "scls_keywords",
    "map_method"
]


def prepare_data():

    df = pd.read_csv(
        MAP_PATH,
        dtype=str,
        usecols=SOURCE_COLUMNS
    )

    # 농산물만 선택
    df = df[df["category"].isin(CATEGORIES)].copy()

    if df.empty:
        raise ValueError("농산물 매핑 데이터가 없습니다.")

    required = [
        "item_name",
        "series",
        "category",
        "how"
    ]

    if df[required].isna().any().any():
        raise ValueError("필수 매핑 정보 결측치 발견")

    for col in SOURCE_COLUMNS:
        df[col] = df[col].str.strip()

    for col in required:
        if df[col].eq("").any():
            raise ValueError(f"빈 문자열 발견: {col}")

    # 기존 SID 구조 유지
    df["sid"] = df["item_name"] + "|" + df["series"]

    if df.duplicated("sid").any():
        raise ValueError("SID 중복 발견")

    # 빈 문자열은 결측치로 처리
    for col in ["mcls", "scls_keywords"]:
        df[col] = df[col].replace("", pd.NA)

    print(f"[MAP] 전체 농산물 시계열: {len(df)}개")

    unmapped = df["mcls"].isna()

    excluded = (
        df["mcls"].notna()
        & df["how"].str.contains("제외", regex=False)
    )

    usable = (
        df["mcls"].notna()
        & ~excluded
    )

    print(f"[MAP] 중분류 미연결: {unmapped.sum()}개")
    print(f"[MAP] 거래량 부족 제외: {excluded.sum()}개")
    print(f"[MAP] 실제 활용 가능: {usable.sum()}개")

    # 기존 매핑 및 제외 사유 보존
    df = df.rename(columns={
        "mcls": "market_mcls",
        "how": "map_method"
    })

    max_lengths = {
        "market_mcls": 50,
        "scls_keywords": 100,
        "map_method": 100
    }

    for col, limit in max_lengths.items():
        if df[col].dropna().str.len().gt(limit).any():
            raise ValueError(f"문자열 길이 초과: {col}")

    return df


def load_data(df):

    with get_connection() as conn:
        with conn.cursor() as cur:

            # DB 품목 ID 조회
            cur.execute("""
                SELECT id, sid, category
                FROM item
            """)

            items = pd.DataFrame(
                cur.fetchall(),
                columns=["item_id", "sid", "category"]
            )

            result = df.merge(
                items,
                on=["sid", "category"],
                how="left",
                validate="one_to_one"
            )

            missing = result[result["item_id"].isna()]

            if not missing.empty:
                raise ValueError(
                    f"DB 품목 연결 실패:\n{missing}"
                )

            print(
                f"[MAP] DB 품목 연결 성공: "
                f"{len(result)}개"
            )

            # 중분류가 존재하는 매핑만 저장
            result = result[
                result["market_mcls"].notna()
            ].copy()

            if result.empty:
                raise ValueError("적재 가능한 매핑이 없습니다.")

            result["item_id"] = (
                result["item_id"].astype(int)
            )

            result = result[DB_COLUMNS]

            # 임시 테이블 생성
            cur.execute("""
                CREATE TEMP TABLE staging_market_map (
                    item_id BIGINT PRIMARY KEY,
                    market_mcls VARCHAR(50) NOT NULL,
                    scls_keywords VARCHAR(100),
                    map_method VARCHAR(100)
                )
                ON COMMIT DROP
            """)

            # COPY 대량 적재
            with cur.copy("""
                COPY staging_market_map (
                    item_id,
                    market_mcls,
                    scls_keywords,
                    map_method
                )
                FROM STDIN
            """) as copy:

                for row in result.itertuples(
                    index=False, name=None
                ):
                    values = tuple(
                        None if pd.isna(value) else value
                        for value in row
                    )

                    copy.write_row(values)

            print("[MAP] 임시 테이블 COPY 완료")
            check_missing_rows(cur, "item_market_map")
            # 기존 매핑 유지 및 변경사항 반영
            cur.execute("""
                INSERT INTO item_market_map (
                    item_id,
                    market_mcls,
                    scls_keywords,
                    map_method
                )
                SELECT
                    item_id,
                    market_mcls,
                    scls_keywords,
                    map_method
                FROM staging_market_map

                ON CONFLICT (item_id)
                DO UPDATE SET
                    market_mcls = EXCLUDED.market_mcls,
                    scls_keywords = EXCLUDED.scls_keywords,
                    map_method = EXCLUDED.map_method

                WHERE (
                    item_market_map.market_mcls,
                    item_market_map.scls_keywords,
                    item_market_map.map_method
                )
                IS DISTINCT FROM (
                    EXCLUDED.market_mcls,
                    EXCLUDED.scls_keywords,
                    EXCLUDED.map_method
                )
            """)

            changed = cur.rowcount

            cur.execute("""
                SELECT
                    COUNT(*),
                    COUNT(*) FILTER (
                        WHERE map_method LIKE '%제외%'
                    ),
                    COUNT(*) FILTER (
                        WHERE map_method NOT LIKE '%제외%'
                    )
                FROM item_market_map
            """)

            total, excluded, usable = cur.fetchone()

    print(f"[MAP] 신규 삽입 및 변경: {changed}행")
    print(f"[MAP] DB 전체 매핑: {total}개")
    print(f"[MAP] 거래량 부족 제외: {excluded}개")
    print(f"[MAP] 실제 활용 가능: {usable}개")


def main():

    start = time.perf_counter()

    print("=" * 50)
    print("가락시장 품목 매핑 PostgreSQL 적재 시작")
    print("=" * 50)

    df = prepare_data()
    load_data(df)

    elapsed = time.perf_counter() - start

    print(f"[MAP] 적재 성공 ({elapsed:.2f}초)")


if __name__ == "__main__":
    main()
