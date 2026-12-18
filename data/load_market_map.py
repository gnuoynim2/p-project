from pathlib import Path

import pandas as pd

from db_config import get_connection


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def nullable(value):
    return None if pd.isna(value) else str(value)


def load():
    mapping = pd.read_csv(
        DATA_DIR / "item_map_used.csv"
    )

    series = pd.read_csv(
        DATA_DIR / "series_list_wholesale.csv"
    )

    keys = ["item_name", "series", "category"]

    require(
        not mapping.duplicated(keys).any(),
        "품목 매핑 중복"
    )

    require(
        not series.duplicated(["sid"]).any(),
        "도매 시계열 중복"
    )

    require(
        len(mapping) == len(series) and len(series) > 0,
        "매핑 파일 행 수 불일치"
    )

    merged = series.merge(
        mapping,
        on=keys,
        how="outer",
        validate="one_to_one",
        indicator=True
    )

    require(
        merged["_merge"].eq("both").all(),
        "매핑 파일 간 품목 불일치"
    )

    rows = []

    for row in merged.to_dict("records"):
        flag = str(row["has_katsale"]).lower()

        require(
            flag in ("true", "false"),
            f"잘못된 has_katsale: {row['sid']}"
        )

        has_katsale = flag == "true"
        mcls = nullable(row["mcls"])
        price_unit = nullable(row["price_unit"])

        require(
            not has_katsale or bool(mcls),
            f"거래량 사용 품목의 중분류 누락: {row['sid']}"
        )

        require(
            bool(price_unit),
            f"AI 가격 단위 누락: {row['sid']}"
        )

        rows.append((
            row["sid"],
            mcls,
            nullable(row["scls_keywords"]),
            nullable(row["how"]),
            has_katsale,
            price_unit
        ))

    print(f"전체 매핑 대상: {len(rows):,}개")
    print(f"중분류 매핑 성공: {merged['mcls'].notna().sum():,}개")
    print(f"거래량 특징 사용: {sum(r[4] for r in rows):,}개")

    with get_connection() as conn:
        with conn.cursor() as cur:

            cur.execute("SELECT current_database()")

            require(
                cur.fetchone()[0] == "gallae_v3",
                "허용되지 않은 DB"
            )

            cur.execute("""
                LOCK TABLE series IN SHARE MODE
            """)

            cur.execute("""
                LOCK TABLE series_market_map
                IN SHARE ROW EXCLUSIVE MODE
            """)

            cur.execute("""
                CREATE TEMP TABLE stg_market_map (
                    sid VARCHAR(150) PRIMARY KEY,
                    market_mcls VARCHAR(50),
                    scls_keywords VARCHAR(100),
                    map_method TEXT,
                    has_katsale BOOLEAN NOT NULL,
                    price_unit VARCHAR(30)
                ) ON COMMIT DROP
            """)

            with cur.copy(
                "COPY stg_market_map FROM STDIN"
            ) as copy:
                for row in rows:
                    copy.write_row(row)

            cur.execute("""
                CREATE TEMP TABLE stg_mapped
                ON COMMIT DROP AS
                SELECT
                    s.series_id,
                    t.market_mcls,
                    t.scls_keywords,
                    t.map_method,
                    t.has_katsale,
                    t.price_unit
                FROM stg_market_map t
                JOIN series s
                  ON s.sid = t.sid
                 AND s.market = '도매'
                 AND s."group" = '농산'
            """)

            cur.execute("""
                ALTER TABLE stg_mapped
                ADD PRIMARY KEY (series_id)
            """)

            cur.execute("""
                SELECT COUNT(*) FROM stg_mapped
            """)

            require(
                cur.fetchone()[0] == len(rows),
                "DB 영구 ID 매핑 실패"
            )

            cur.execute("""
                SELECT COUNT(*)
                FROM series s
                WHERE s.market = '도매'
                  AND s."group" = '농산'
                  AND NOT EXISTS (
                      SELECT 1
                      FROM stg_mapped t
                      WHERE t.series_id = s.series_id
                  )
            """)

            require(
                cur.fetchone()[0] == 0,
                "일부 농산물 도매 시계열 매핑 누락"
            )

            cur.execute("""
                SELECT COUNT(*)
                FROM series_market_map m
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM stg_mapped t
                    WHERE t.series_id = m.series_id
                )
            """)

            require(
                cur.fetchone()[0] == 0,
                "기존 매핑 데이터 누락"
            )

            cur.execute("""
                INSERT INTO series_market_map (
                    series_id,
                    market_mcls,
                    scls_keywords,
                    map_method,
                    has_katsale,
                    price_unit
                )
                SELECT
                    series_id,
                    market_mcls,
                    scls_keywords,
                    map_method,
                    has_katsale,
                    price_unit
                FROM stg_mapped
                ON CONFLICT (series_id)
                DO UPDATE SET
                    market_mcls = EXCLUDED.market_mcls,
                    scls_keywords = EXCLUDED.scls_keywords,
                    map_method = EXCLUDED.map_method,
                    has_katsale = EXCLUDED.has_katsale,
                    price_unit = EXCLUDED.price_unit
                WHERE ROW(
                    series_market_map.market_mcls,
                    series_market_map.scls_keywords,
                    series_market_map.map_method,
                    series_market_map.has_katsale,
                    series_market_map.price_unit
                ) IS DISTINCT FROM ROW(
                    EXCLUDED.market_mcls,
                    EXCLUDED.scls_keywords,
                    EXCLUDED.map_method,
                    EXCLUDED.has_katsale,
                    EXCLUDED.price_unit
                )
            """)

            print(f"신규/변경 매핑: {cur.rowcount:,}개")

            cur.execute("""
                SELECT COUNT(*) FROM series_market_map
            """)

            count = cur.fetchone()[0]

            require(
                count == len(rows),
                "최종 매핑 행 수 불일치"
            )

            print(f"최종 DB 매핑: {count:,}개")

    print("LOAD MARKET MAP SUCCESS")


if __name__ == "__main__":
    load()
