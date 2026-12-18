import csv
import time

from pathlib import Path
from datetime import date
from decimal import Decimal

from db_config import get_connection
from sync_guard import check_missing_rows


BASE_DIR = Path(__file__).resolve().parent

CSV_PATH = (
    BASE_DIR / "data" / "clean" / "weather_daily.csv"
)

COLUMNS = [
    "region_group",
    "date",
    "temp_avg",
    "temp_min",
    "temp_max",
    "rain_mm",
    "sunshine_hr",
    "snow_cm",
    "humidity",
    "wind_max",
    "frost_share",
    "cold_share",
    "heat_share",
    "heavy_rain_share"
]

VALUE_COLUMNS = COLUMNS[2:]

REGIONS = {
    "수도권", "강원", "충북", "충남",
    "전북", "전남", "경북", "경남", "제주"
}

SHARE_COLUMNS = {
    "frost_share",
    "cold_share",
    "heat_share",
    "heavy_rain_share"
}


def prepare_data():
    rows = []
    keys = set()
    regions = set()

    with CSV_PATH.open(
        "r", encoding="utf-8-sig", newline=""
    ) as f:

        reader = csv.DictReader(f)

        missing = set(COLUMNS) - set(reader.fieldnames or [])

        if missing:
            raise ValueError(f"필수 컬럼 누락: {missing}")

        for row in reader:
            region = row["region_group"]
            obs_date = date.fromisoformat(row["date"])

            if region not in REGIONS:
                raise ValueError(f"잘못된 지역: {region}")

            key = (region, obs_date)

            if key in keys:
                raise ValueError(f"중복 데이터: {key}")

            keys.add(key)
            regions.add(region)

            values = []

            for col in VALUE_COLUMNS:
                raw = row[col].strip()

                if not raw:
                    raise ValueError(
                        f"지역별 기상 결측값: {key}, {col}"
                    )

                value = Decimal(raw)

                if not value.is_finite():
                    raise ValueError(
                        f"비정상 수치: {key}, {col}"
                    )

                if col in SHARE_COLUMNS:
                    if not 0 <= value <= 1:
                        raise ValueError(
                            f"비율 범위 오류: {key}, {col}"
                        )

                if col == "humidity":
                    if not 0 <= value <= 100:
                        raise ValueError(
                            f"습도 범위 오류: {key}"
                        )

                if col in {
                    "rain_mm", "sunshine_hr",
                    "snow_cm", "wind_max"
                } and value < 0:
                    raise ValueError(
                        f"음수 기상 수치: {key}, {col}"
                    )

                values.append(value)

            rows.append((region, obs_date, *values))

    if not rows:
        raise ValueError("기상 데이터 없음")

    if regions != REGIONS:
        raise ValueError(
            f"누락 지역: {REGIONS - regions}"
        )

    print(f"[WEATHER] 원본 데이터: {len(rows):,}행")
    print(f"[WEATHER] 지역 수: {len(regions)}개")

    return rows


def load():
    start = time.perf_counter()

    rows = prepare_data()

    columns = ", ".join(COLUMNS)

    updates = ", ".join(
        f"{c} = EXCLUDED.{c}"
        for c in VALUE_COLUMNS
    )

    old_values = ", ".join(
        f"weather_daily.{c}"
        for c in VALUE_COLUMNS
    )

    new_values = ", ".join(
        f"EXCLUDED.{c}"
        for c in VALUE_COLUMNS
    )

    with get_connection() as conn:
        with conn.cursor() as cur:

            cur.execute("SELECT current_database()")

            if cur.fetchone()[0] != "gallae_v3":
                raise RuntimeError("허용되지 않은 DB")

            cur.execute("""
                CREATE TEMP TABLE staging_weather_region
                (LIKE weather_daily INCLUDING ALL)
                ON COMMIT DROP
            """)

            with cur.copy(
                f"COPY staging_weather_region "
                f"({columns}) FROM STDIN"
            ) as copy:
                for row in rows:
                    copy.write_row(row)

            cur.execute("ANALYZE staging_weather_region")

            check_missing_rows(cur, "weather_daily")

            cur.execute(f"""
                INSERT INTO weather_daily ({columns})
                SELECT {columns}
                FROM staging_weather_region
                ON CONFLICT (region_group, date)
                DO UPDATE SET {updates}
                WHERE ROW({old_values})
                IS DISTINCT FROM ROW({new_values})
            """)

            changed = cur.rowcount

            cur.execute("""
                SELECT
                    COUNT(*),
                    MIN(date),
                    MAX(date),
                    COUNT(DISTINCT region_group)
                FROM weather_daily
            """)

            total, first, last, regions = cur.fetchone()

            if total != len(rows):
                raise RuntimeError("최종 행 수 불일치")

    print(f"[WEATHER] 신규/변경: {changed:,}행")
    print(f"[WEATHER] 전체: {total:,}행")
    print(f"[WEATHER] 기간: {first} ~ {last}")
    print(f"[WEATHER] 지역 수: {regions}개")

    elapsed = time.perf_counter() - start

    print(f"LOAD WEATHER REGION SUCCESS ({elapsed:.2f}초)")


if __name__ == "__main__":
    load()
