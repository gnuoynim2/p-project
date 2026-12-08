import csv
from pathlib import Path
from datetime import date
from decimal import Decimal

from db_config import get_connection


BASE_DIR = Path(__file__).resolve().parent
CLEAN_DIR = BASE_DIR / "data" / "clean"

SERIES_FILE = CLEAN_DIR / "series.csv"
PRICE_FILE = CLEAN_DIR / "price_daily.csv"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_csv(path):
    with path.open(
        "r", encoding="utf-8-sig", newline=""
    ) as f:
        return list(csv.DictReader(f))


def optional_decimal(value):
    if value is None or value.strip() == "":
        return None

    result = Decimal(value)

    require(
        result.is_finite() and result > 0,
        f"잘못된 단위 무게: {value}"
    )

    return result


def prepare_data():
    all_series = read_csv(SERIES_FILE)
    all_prices = read_csv(PRICE_FILE)

    source_ids = set()
    natural_keys = set()
    agri_ids = set()
    series_rows = []
    price_rows = []
    price_keys = set()
    series_meta = {}
    price_stats = {}

    for row in all_series:
        source_id = int(row["series_id"])
        key = (row["market"], row["sid"])

        require(
            source_id not in source_ids,
            f"CSV series_id 중복: {source_id}"
        )

        require(
            key not in natural_keys,
            f"market + sid 중복: {key}"
        )

        source_ids.add(source_id)
        natural_keys.add(key)

        if row["group"] != "농산":
            continue

        require(
            row["market"] in ("소매", "도매"),
            f"잘못된 market: {row['market']}"
        )

        for field in (
            "category", "item_name",
            "series_name", "sid", "unit"
        ):
            require(
                bool(row[field].strip()),
                f"필수 시계열 정보 누락: {source_id}, {field}"
            )

        first_date = date.fromisoformat(row["first_date"])
        last_date = date.fromisoformat(row["last_date"])
        n_days = int(row["n_days"])

        require(
            first_date <= last_date and n_days > 0,
            f"잘못된 시계열 기간: {source_id}"
        )

        agri_ids.add(source_id)

        series_meta[source_id] = (
            first_date, last_date, n_days
        )

        series_rows.append((
            source_id,
            row["market"],
            row["group"],
            row["category"],
            row["item_name"],
            row["series_name"],
            row["sid"],
            row["unit"],
            optional_decimal(row["kg_per_unit"]),
            first_date,
            last_date,
            n_days
        ))

    for row in all_prices:
        source_id = int(row["series_id"])

        require(
            source_id in source_ids,
            f"미등록 CSV series_id: {source_id}"
        )

        if source_id not in agri_ids:
            continue

        price_date = date.fromisoformat(row["date"])
        price = Decimal(row["price"])

        require(
            price.is_finite() and price > 0,
            f"잘못된 가격: {source_id}, {price_date}"
        )

        require(
            price == price.quantize(Decimal("0.01")),
            f"가격 소수점 정밀도 초과: {price}"
        )

        key = (source_id, price_date)

        require(
            key not in price_keys,
            f"가격 데이터 중복: {key}"
        )

        require(
            bool(row["unit"].strip()),
            f"가격 단위 누락: {key}"
        )

        price_keys.add(key)

        if source_id not in price_stats:
            price_stats[source_id] = [
                price_date, price_date, 0
            ]

        stats = price_stats[source_id]
        stats[0] = min(stats[0], price_date)
        stats[1] = max(stats[1], price_date)
        stats[2] += 1

        price_rows.append((
            source_id,
            price_date,
            price,
            row["unit"],
            row["kind_used"] or None,
            row["rank_used"] or None
        ))

    require(bool(series_rows), "농산물 시계열 없음")
    require(bool(price_rows), "농산물 가격 데이터 없음")

    for source_id, expected in series_meta.items():
        actual = price_stats.get(source_id)

        require(
            actual is not None
            and tuple(actual) == expected,
            f"시계열 기간/행 수 불일치: {source_id}"
        )

    print(f"농산물 시계열: {len(series_rows):,}개")
    print(f"농산물 가격: {len(price_rows):,}행")

    return series_rows, price_rows


def load():
    series_rows, price_rows = prepare_data()

    with get_connection() as conn:
        with conn.cursor() as cur:

            cur.execute("SELECT current_database()")
            db_name = cur.fetchone()[0]

            require(
                db_name == "gallae_v3",
                f"허용되지 않은 DB: {db_name}"
            )

            print(f"접속 DB: {db_name}")

            cur.execute("""
                LOCK TABLE series, price_daily
                IN SHARE ROW EXCLUSIVE MODE
            """)

            # CSV 임시 ID를 포함한 스테이징 테이블
            cur.execute("""
                CREATE TEMP TABLE stg_series (
                    source_id INTEGER PRIMARY KEY,
                    market VARCHAR(10) NOT NULL,
                    "group" VARCHAR(10) NOT NULL,
                    category VARCHAR(20) NOT NULL,
                    item_name VARCHAR(50) NOT NULL,
                    series_name VARCHAR(100) NOT NULL,
                    sid VARCHAR(150) NOT NULL,
                    unit VARCHAR(30),
                    kg_per_unit NUMERIC(10,4),
                    first_date DATE,
                    last_date DATE,
                    n_days INTEGER,
                    UNIQUE (market, sid)
                ) ON COMMIT DROP
            """)

            cur.execute("""
                CREATE TEMP TABLE stg_prices (
                    source_id INTEGER NOT NULL,
                    date DATE NOT NULL,
                    price NUMERIC(12,2) NOT NULL,
                    unit VARCHAR(30),
                    kind_used VARCHAR(100),
                    rank_used VARCHAR(30),
                    PRIMARY KEY (source_id, date)
                ) ON COMMIT DROP
            """)

            with cur.copy(
                "COPY stg_series FROM STDIN"
            ) as copy:
                for row in series_rows:
                    copy.write_row(row)

            with cur.copy(
                "COPY stg_prices FROM STDIN"
            ) as copy:
                for row in price_rows:
                    copy.write_row(row)

            # 기존 시계열 누락 검사
            cur.execute("""
                SELECT COUNT(*)
                FROM series s
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM stg_series t
                    WHERE t.market = s.market
                      AND t.sid = s.sid
                )
            """)

            missing_series = cur.fetchone()[0]

            require(
                missing_series == 0,
                f"기존 시계열 누락: {missing_series}개"
            )

            # 신규 시계열에만 영구 ID 부여
            cur.execute("""
                INSERT INTO series (
                    market, "group", category,
                    item_name, series_name, sid,
                    unit, kg_per_unit,
                    first_date, last_date, n_days
                )
                SELECT
                    market, "group", category,
                    item_name, series_name, sid,
                    unit, kg_per_unit,
                    first_date, last_date, n_days
                FROM stg_series t
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM series s
                    WHERE s.market = t.market
                      AND s.sid = t.sid
                )
                ORDER BY market, sid
            """)

            print(f"신규 시계열: {cur.rowcount:,}개")

            # 기존 영구 ID를 유지하면서 정보만 갱신
            cur.execute("""
                UPDATE series s
                SET
                    "group" = t."group",
                    category = t.category,
                    item_name = t.item_name,
                    series_name = t.series_name,
                    unit = t.unit,
                    kg_per_unit = t.kg_per_unit,
                    first_date = t.first_date,
                    last_date = t.last_date,
                    n_days = t.n_days
                FROM stg_series t
                WHERE s.market = t.market
                  AND s.sid = t.sid
                  AND ROW(
                      s."group", s.category,
                      s.item_name, s.series_name,
                      s.unit, s.kg_per_unit,
                      s.first_date, s.last_date,
                      s.n_days
                  ) IS DISTINCT FROM ROW(
                      t."group", t.category,
                      t.item_name, t.series_name,
                      t.unit, t.kg_per_unit,
                      t.first_date, t.last_date,
                      t.n_days
                  )
            """)

            print(f"변경 시계열: {cur.rowcount:,}개")

            # CSV 임시 ID -> DB 영구 ID
            cur.execute("""
                CREATE TEMP TABLE stg_id_map
                ON COMMIT DROP AS
                SELECT
                    t.source_id,
                    s.series_id
                FROM stg_series t
                JOIN series s
                  ON s.market = t.market
                 AND s.sid = t.sid
            """)

            cur.execute("""
                ALTER TABLE stg_id_map
                ADD PRIMARY KEY (source_id),
                ADD UNIQUE (series_id)
            """)

            cur.execute("SELECT COUNT(*) FROM stg_id_map")

            require(
                cur.fetchone()[0] == len(series_rows),
                "영구 ID 매핑 실패"
            )

            cur.execute("""
                CREATE TEMP TABLE stg_mapped_prices
                ON COMMIT DROP AS
                SELECT
                    m.series_id,
                    p.date,
                    p.price,
                    p.unit,
                    p.kind_used,
                    p.rank_used
                FROM stg_prices p
                JOIN stg_id_map m
                  ON m.source_id = p.source_id
            """)

            cur.execute("""
                ALTER TABLE stg_mapped_prices
                ADD PRIMARY KEY (series_id, date)
            """)

            cur.execute("""
                SELECT COUNT(*) FROM stg_mapped_prices
            """)

            require(
                cur.fetchone()[0] == len(price_rows),
                "가격 ID 매핑 중 데이터 누락"
            )

            cur.execute("ANALYZE stg_mapped_prices")

            # 기존 가격 데이터 누락 방지
            cur.execute("""
                SELECT COUNT(*)
                FROM price_daily p
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM stg_mapped_prices t
                    WHERE t.series_id = p.series_id
                      AND t.date = p.date
                )
            """)

            missing_prices = cur.fetchone()[0]

            require(
                missing_prices == 0,
                f"기존 가격 데이터 누락: {missing_prices}행"
            )

            # 실제 가격 UPSERT
            cur.execute("""
                INSERT INTO price_daily (
                    series_id, date, price,
                    unit, kind_used, rank_used
                )
                SELECT
                    series_id, date, price,
                    unit, kind_used, rank_used
                FROM stg_mapped_prices
                ON CONFLICT (series_id, date)
                DO UPDATE SET
                    price = EXCLUDED.price,
                    unit = EXCLUDED.unit,
                    kind_used = EXCLUDED.kind_used,
                    rank_used = EXCLUDED.rank_used
                WHERE ROW(
                    price_daily.price,
                    price_daily.unit,
                    price_daily.kind_used,
                    price_daily.rank_used
                ) IS DISTINCT FROM ROW(
                    EXCLUDED.price,
                    EXCLUDED.unit,
                    EXCLUDED.kind_used,
                    EXCLUDED.rank_used
                )
            """)

            print(f"신규/변경 가격: {cur.rowcount:,}행")

            cur.execute("SELECT COUNT(*) FROM series")
            db_series_count = cur.fetchone()[0]

            cur.execute("SELECT COUNT(*) FROM price_daily")
            db_price_count = cur.fetchone()[0]

            require(
                db_series_count == len(series_rows),
                "최종 시계열 행 수 불일치"
            )

            require(
                db_price_count == len(price_rows),
                "최종 가격 행 수 불일치"
            )

            print(f"최종 DB 시계열: {db_series_count:,}개")
            print(f"최종 DB 가격: {db_price_count:,}행")

    print("LOAD SERIES AND PRICES SUCCESS")


if __name__ == "__main__":
    load()
