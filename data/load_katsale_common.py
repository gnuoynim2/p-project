import csv
import time

from pathlib import Path
from datetime import date
from decimal import Decimal

from db_config import get_connection
from agriculture_config import AGRICULTURE_LCLS


BASE_DIR = Path(__file__).resolve().parent
CLEAN_DIR = BASE_DIR / "data" / "clean"


CONFIG = {
    "katsale_daily": {
        "file": "katsale_daily.csv",
        "staging": "staging_katsale",
        "keys": ["date", "lcls", "mcls", "scls"],
        "values": ["qty_kg", "amount"]
    },

    "katsale_origin_daily": {
        "file": "katsale_origin_daily.csv",
        "staging": "staging_katsale_origin",
        "keys": [
            "date", "lcls", "mcls", "region_group"
        ],
        "values": ["qty_kg"]
    }
}


def prepare_row(row, columns):

    result = []

    for col in columns:

        value = row[col]

        if col == "date":
            value = date.fromisoformat(value)

        elif col in {"qty_kg", "amount"}:

            value = Decimal(value)

            if not value.is_finite():
                raise ValueError(
                    f"비정상 숫자: {row}"
                )

            if col == "amount":
                if value != value.to_integral_value():
                    raise ValueError(
                        f"거래금액 소수점: {row}"
                    )

        elif col == "scls":

            # 빈 소분류는 NULL로 유지
            value = value if value.strip() else None

        elif not value.strip():

            raise ValueError(
                f"필수 값 누락: {col}, {row}"
            )

        result.append(value)

    return tuple(result)


def load(table):

    start = time.perf_counter()

    if table not in CONFIG:
        raise ValueError("허용되지 않은 테이블")

    cfg = CONFIG[table]

    staging = cfg["staging"]
    keys = cfg["keys"]
    values = cfg["values"]
    columns = keys + values

    column_sql = ", ".join(columns)
    key_sql = ", ".join(keys)

    updates = ", ".join(
        f"{c} = EXCLUDED.{c}"
        for c in values
    )

    old_values = ", ".join(
        f"{table}.{c}" for c in values
    )

    new_values = ", ".join(
        f"EXCLUDED.{c}" for c in values
    )

    source = CLEAN_DIR / cfg["file"]

    total = 0
    included = 0
    excluded = 0

    negative_qty = 0
    negative_amount = 0

    print("=" * 60)
    print(f"{table} PostgreSQL 적재 시작")
    print("=" * 60)

    with get_connection() as conn:
        with conn.cursor() as cur:

            cur.execute("""
                SELECT current_database(),
                       inet_server_addr()::text
            """)

            db_name, server_addr = cur.fetchone()

            if (
                db_name != "gallae_v3"
            ):
                raise RuntimeError(
                    "허용되지 않은 DB 연결"
                )

            cur.execute(
                "SET LOCAL lock_timeout = '10s'"
            )

            cur.execute(
                "SET LOCAL statement_timeout = '300s'"
            )

            cur.execute(f"""
                CREATE TEMP TABLE {staging}
                (LIKE {table} INCLUDING ALL)
                ON COMMIT DROP
            """)

            with source.open(
                "r",
                encoding="utf-8-sig",
                newline=""
            ) as f:

                reader = csv.DictReader(f)

                missing = (
                    set(columns)
                    - set(reader.fieldnames or [])
                )

                if missing:
                    raise ValueError(
                        f"필수 컬럼 누락: {missing}"
                    )

                with cur.copy(f"""
                    COPY {staging} ({column_sql})
                    FROM STDIN
                """) as copy:

                    for row in reader:

                        total += 1

                        if row["lcls"] not in AGRICULTURE_LCLS:
                            excluded += 1
                            continue

                        data = prepare_row(
                            row, columns
                        )

                        if Decimal(row["qty_kg"]) < 0:
                            negative_qty += 1

                        if "amount" in row:
                            if Decimal(row["amount"]) < 0:
                                negative_amount += 1

                        copy.write_row(data)

                        included += 1

                        if included % 200000 == 0:
                            print(
                                f"[COPY] {included:,}행"
                            )

            if included == 0:
                raise ValueError(
                    "적재 대상 데이터 없음"
                )

            print(f"[SOURCE] 전체: {total:,}행")
            print(f"[SOURCE] 적재: {included:,}행")
            print(f"[SOURCE] 제외: {excluded:,}행")

            print(
                f"[SOURCE] 음수 거래량: "
                f"{negative_qty:,}행"
            )

            print(
                f"[SOURCE] 음수 거래금액: "
                f"{negative_amount:,}행"
            )

            cur.execute(f"ANALYZE {staging}")

            cur.execute(f"""
                LOCK TABLE {table}
                IN SHARE ROW EXCLUSIVE MODE
            """)

            cur.execute(f"""
                SELECT COUNT(*)
                FROM {staging}
            """)

            if cur.fetchone()[0] != included:
                raise RuntimeError(
                    "임시 테이블 행 수 불일치"
                )

            # NULL이 포함된 키도 안전하게 비교
            print("[SYNC] 누락 검사 시작")

            cur.execute(f"""
                SELECT COUNT(*)
                FROM (
                    SELECT {key_sql}
                    FROM {table}

                    EXCEPT

                    SELECT {key_sql}
                    FROM {staging}
                ) AS missing
            """)

            missing_count = cur.fetchone()[0]

            print(
                f"[SYNC] 삭제 후보: "
                f"{missing_count:,}행"
            )

            if missing_count:
                raise RuntimeError(
                    "기존 데이터 누락 발견. "
                    "적재를 중단합니다."
                )

            print("[UPSERT] 데이터 적재 시작")

            cur.execute(f"""
                INSERT INTO {table} ({column_sql})

                SELECT {column_sql}
                FROM {staging}

                ON CONFLICT ({key_sql})
                DO UPDATE SET {updates}

                WHERE ROW({old_values})
                IS DISTINCT FROM
                ROW({new_values})
            """)

            changed = cur.rowcount

            cur.execute(f"""
                SELECT
                    COUNT(*),
                    MIN(date),
                    MAX(date),
                    SUM(qty_kg)
                FROM {table}
            """)

            count, first, last, qty = cur.fetchone()

            if count != included:
                raise RuntimeError(
                    "최종 적재 행 수 불일치"
                )

            cur.execute(f"""
                SELECT SUM(qty_kg)
                FROM {staging}
            """)

            if cur.fetchone()[0] != qty:
                raise RuntimeError(
                    "거래량 합계 불일치"
                )

            if "amount" in values:

                cur.execute(f"""
                    SELECT
                        (SELECT SUM(amount)
                         FROM {table})
                        =
                        (SELECT SUM(amount)
                         FROM {staging})
                """)

                if not cur.fetchone()[0]:
                    raise RuntimeError(
                        "거래금액 합계 불일치"
                    )

    print(f"[DB] 신규/변경: {changed:,}행")
    print(f"[DB] 전체: {count:,}행")
    print(f"[DB] 기간: {first} ~ {last}")
    print(f"[DB] 거래량 합계: {qty:,}kg")

    elapsed = time.perf_counter() - start

    print(
        f"LOAD {table.upper()} SUCCESS "
        f"({elapsed:.2f}초)"
    )
