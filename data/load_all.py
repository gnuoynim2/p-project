import argparse
import fcntl
import hashlib
import subprocess
import sys
import time

from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

from psycopg import sql
from db_config import get_connection


BASE = Path(__file__).resolve().parent
STATE = BASE / "state"

LOADERS = [
    ("시계열 및 가격", "load_series_prices.py"),
    ("품목 매핑", "load_market_map.py"),
    ("관측소별 기상", "load_asos.py"),
    ("지역별 기상", "load_weather_region.py"),
    ("품목별 정산정보", "load_katsale.py"),
    ("산지별 정산정보", "load_katsale_origin.py"),
    ("시계열별 거래량", "load_trade_items.py"),
    ("산지별 거래량", "load_trade_origin.py")
]

TARGET_TABLES = [
    "series",
    "price_daily",
    "series_market_map",
    "weather_station_daily",
    "weather_daily",
    "katsale_daily",
    "katsale_origin_daily",
    "trade_item_daily",
    "trade_origin_daily"
]

PROTECTED_TABLES = [
    "weather_station",
    "prediction",
    "model_score",
    "model_score_summary",
    "forecast_factor",
    "watchlist",
    "menu",
    "menu_ingredient"
]

INPUT_FILES = [
    "data/clean/series.csv",
    "data/clean/price_daily.csv",
    "data/clean/weather_daily.csv",
    "data/clean/katsale_daily.csv",
    "data/clean/katsale_origin_daily.csv",
    "data/item_map_used.csv",
    "data/series_list_wholesale.csv",
    "data/train_wholesale.csv.gz",
    "raw/asos/asos_daily.csv",
    "raw/katsale/katsale_items.csv",
    "raw/katsale/katsale_origin.csv",
    "raw/kamis/kamis_bydate.csv"
]


def now():

    return datetime.now(
        ZoneInfo("Asia/Seoul")
    ).strftime("%Y-%m-%d %H:%M:%S")


def sha256(path):

    with path.open("rb") as f:
        return hashlib.file_digest(
            f, "sha256"
        ).hexdigest()


def fingerprints():

    result = {}

    for name in INPUT_FILES:

        path = BASE / name

        if not path.is_file():
            raise FileNotFoundError(path)

        if path.stat().st_size == 0:
            raise RuntimeError(
                f"빈 입력 파일: {name}"
            )

        result[name] = sha256(path)

    return result


def check_loaders():

    for _, name in LOADERS:

        path = BASE / name

        if not path.is_file():
            raise FileNotFoundError(path)

        compile(
            path.read_text(encoding="utf-8"),
            str(path),
            "exec"
        )

        print(f"[LOADER OK] {name}")


def database_snapshot():

    counts = {}
    protected_hashes = {}

    with get_connection() as conn:


        with conn.cursor() as cur:

            cur.execute("""
                SET TRANSACTION ISOLATION LEVEL
                REPEATABLE READ
            """)

            cur.execute(
                "SELECT current_database()"
            )

            db = cur.fetchone()[0]

            if db != "gallae_v3":
                raise RuntimeError(
                    f"잘못된 연결 DB: {db}"
                )

            cur.execute("""
                SELECT tablename
                FROM pg_tables
                WHERE schemaname = 'public'
            """)

            tables = {
                row[0]
                for row in cur.fetchall()
            }

            expected = set(
                TARGET_TABLES + PROTECTED_TABLES
            )

            missing = expected - tables

            if missing:
                raise RuntimeError(
                    f"필수 테이블 누락: {missing}"
                )

            for table in sorted(expected):

                cur.execute(
                    sql.SQL(
                        "SELECT COUNT(*) FROM public.{}"
                    ).format(
                        sql.Identifier(table)
                    )
                )

                counts[table] = cur.fetchone()[0]

            # 변경하면 안 되는 테이블의 내용 검사
            for table in PROTECTED_TABLES:

                cur.execute(
                    sql.SQL("""
                        SELECT to_jsonb(t)::text
                        FROM public.{} AS t
                        ORDER BY to_jsonb(t)::text
                    """).format(
                        sql.Identifier(table)
                    )
                )

                digest = hashlib.sha256()

                for row in cur:
                    digest.update(
                        row[0].encode("utf-8")
                    )
                    digest.update(b"\n")

                protected_hashes[table] = (
                    digest.hexdigest()
                )

    return counts, protected_hashes


def run_loaders(expected_inputs):

    results = []

    for index, (label, name) in enumerate(
        LOADERS, start=1
    ):

        print("\n" + "=" * 60)
        print(
            f"[{index}/{len(LOADERS)}] "
            f"{label}"
        )
        print(f"실행 파일: {name}")
        print(f"시작 시각: {now()}")
        print("=" * 60)

        if fingerprints() != expected_inputs:
            raise RuntimeError(
                "적재 중 입력 파일 변경 감지"
            )

        start = time.monotonic()

        result = subprocess.run(
            [
                sys.executable,
                "-u",
                str(BASE / name)
            ],
            cwd=BASE
        )

        elapsed = time.monotonic() - start

        results.append(
            (name, result.returncode, elapsed)
        )

        if result.returncode != 0:

            print(
                f"[FAIL] {name}: "
                f"EXIT CODE {result.returncode}"
            )

            print(
                "이후 적재 단계 실행 중단"
            )

            print(
                "앞서 성공한 적재는 "
                "이미 커밋되었을 수 있습니다."
            )

            raise RuntimeError(
                f"적재 실패: {name}"
            )

        print(
            f"[SUCCESS] {name}: "
            f"{elapsed:.2f}초"
        )

    return results


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--check",
        action="store_true",
        help="입력 파일 및 DB 연결만 검사"
    )

    args = parser.parse_args()

    start = time.monotonic()

    STATE.mkdir(
        parents=True, exist_ok=True
    )

    with (STATE / "load_all.lock").open("a") as lock:

        fcntl.flock(
            lock,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

        print("=" * 60)
        print("PostgreSQL 통합 자동 적재")
        print(f"시작 시각: {now()}")
        print("=" * 60)

        print("\n[1/4] 실행 환경 검사")

        check_loaders()

        expected_inputs = fingerprints()

        print(
            f"[INPUT OK] "
            f"{len(expected_inputs)}개 파일"
        )

        before, protected_before = (
            database_snapshot()
        )

        print("[DB OK] gallae_v3")
        print(f"[DB] 테이블: {len(before)}개")
        print(
            f"[DB] 전체 데이터: "
            f"{sum(before.values()):,}행"
        )

        if args.check:

            print("\nLOAD ALL CHECK SUCCESS")
            return

        print("\n[2/4] 개별 적재 실행")

        results = run_loaders(
            expected_inputs
        )

        print("\n[3/4] 최종 무결성 검사")

        if fingerprints() != expected_inputs:
            raise RuntimeError(
                "입력 파일 무결성 불일치"
            )

        after, protected_after = (
            database_snapshot()
        )

        for table in PROTECTED_TABLES:

            if (
                before[table] != after[table]
                or protected_before[table]
                != protected_after[table]
            ):
                raise RuntimeError(
                    f"보호 테이블 변경: {table}"
                )

            print(
                f"[PROTECTED OK] {table}"
            )

        for table in TARGET_TABLES:

            if after[table] < before[table]:
                raise RuntimeError(
                    f"기존 데이터 감소: {table}"
                )

        print("\n[4/4] 통합 적재 결과")

        print("-" * 72)

        for table in sorted(after):

            delta = after[table] - before[table]

            print(
                f"{table:25s} "
                f"{before[table]:>12,} -> "
                f"{after[table]:>12,} "
                f"({delta:+,})"
            )

        print("-" * 72)

        print(
            f"전체 데이터: "
            f"{sum(after.values()):,}행"
        )

        print(
            f"전체 증가량: "
            f"{sum(after.values()) - sum(before.values()):+,}행"
        )

        print(
            f"적재 성공: "
            f"{len(results)}/{len(LOADERS)}"
        )

        for name, code, elapsed in results:

            print(
                f"[OK] {name}: "
                f"{elapsed:.2f}초"
            )

        print(
            f"\n전체 처리 시간: "
            f"{time.monotonic() - start:.2f}초"
        )

        print("LOAD ALL SUCCESS")


if __name__ == "__main__":
    main()
