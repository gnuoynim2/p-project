from sync_guard import check_missing_rows
import math
import time
from pathlib import Path

import pandas as pd
from db_config import get_connection


BASE_DIR = Path(__file__).resolve().parent
CSV_PATH = BASE_DIR / "raw" / "asos" / "asos_daily.csv"

COLUMN_MAP = {
    "stn_id": "station_id",
    "date": "obs_date",
    "avgTa": "avg_temp",
    "minTa": "min_temp",
    "maxTa": "max_temp",
    "sumRn": "rainfall",
    "hr1MaxRn": "hr1_max_rain",
    "sumSsHr": "sunshine",
    "ddMes": "snowfall",
    "avgRhm": "humidity",
    "avgWs": "wind_speed",
    "maxWs": "max_wind",
    "maxInsWs": "max_ins_wind"
}

DB_COLUMNS = list(COLUMN_MAP.values())
VALUE_COLUMNS = DB_COLUMNS[2:]


def prepare_data():
    if not CSV_PATH.exists():
        raise FileNotFoundError(CSV_PATH)

    df = pd.read_csv(CSV_PATH, low_memory=False)

    # 필수 컬럼 검사
    missing = set(COLUMN_MAP) - set(df.columns)

    if missing:
        raise ValueError(f"필수 컬럼 누락: {missing}")

    # DB 컬럼에 맞게 선택 및 이름 변경
    df = df[list(COLUMN_MAP)].rename(columns=COLUMN_MAP)

    if df.empty:
        raise ValueError("원본 데이터가 비어 있습니다.")

    # 기본키 검증
    if df[["station_id", "obs_date"]].isna().any().any():
        raise ValueError("기본키에 결측치가 있습니다.")

    station_ids = pd.to_numeric(
        df["station_id"], errors="raise"
    )

    if not station_ids.map(
        lambda x: math.isfinite(x) and x % 1 == 0
    ).all():
        raise ValueError("잘못된 관측소 번호")

    df["station_id"] = station_ids.astype(int)

    df["obs_date"] = pd.to_datetime(
        df["obs_date"],
        format="%Y-%m-%d",
        errors="raise"
    ).dt.date

    # 수치형 데이터 검증
    for col in VALUE_COLUMNS:
        df[col] = pd.to_numeric(
            df[col], errors="raise"
        )

        if not df[col].dropna().map(math.isfinite).all():
            raise ValueError(f"비정상 수치 발견: {col}")

    # 중복 검증
    duplicates = df.duplicated(
        ["station_id", "obs_date"]
    ).sum()

    if duplicates:
        raise ValueError(f"중복 데이터: {duplicates}건")

    df = df.sort_values(
        ["station_id", "obs_date"]
    ).reset_index(drop=True)

    print(f"[ASOS] 원본 데이터: {len(df):,}행")
    print(
        f"[ASOS] 날짜 범위: "
        f"{df['obs_date'].min()} ~ "
        f"{df['obs_date'].max()}"
    )

    return df


def load_data(df):
    columns = ", ".join(DB_COLUMNS)

    update_clause = ", ".join(
        f"{col} = EXCLUDED.{col}"
        for col in VALUE_COLUMNS
    )

    old_values = ", ".join(
        f"weather_station_daily.{col}"
        for col in VALUE_COLUMNS
    )

    new_values = ", ".join(
        f"EXCLUDED.{col}"
        for col in VALUE_COLUMNS
    )

    with get_connection() as conn:
        with conn.cursor() as cur:

            cur.execute("SELECT current_database()")

            if cur.fetchone()[0] != "gallae_v3":
                raise RuntimeError("허용되지 않은 DB")


            # 등록된 관측소 확인
            cur.execute("SELECT id FROM weather_station")
            registered = {row[0] for row in cur.fetchall()}

            unknown = set(df["station_id"]) - registered

            if unknown:
                raise ValueError(
                    f"미등록 관측소: {unknown}"
                )

            # 임시 테이블 생성
            cur.execute("""
                CREATE TEMP TABLE staging_weather
                (LIKE weather_station_daily INCLUDING DEFAULTS)
                ON COMMIT DROP
            """)

            # COPY를 이용한 대량 적재
            with cur.copy(
                f"COPY staging_weather ({columns}) FROM STDIN"
            ) as copy:

                for row in df[DB_COLUMNS].itertuples(
                    index=False, name=None
                ):
                    values = tuple(
                        None if pd.isna(value) else value
                        for value in row
                    )

                    copy.write_row(values)

            print("[ASOS] 임시 테이블 COPY 완료")
            cur.execute("ANALYZE staging_weather")

            cur.execute("SET LOCAL lock_timeout = '10s'")
            cur.execute("SET LOCAL statement_timeout = '60s'")

            check_missing_rows(cur, "weather_station_daily")
            # 신규 데이터 삽입 및 변경 데이터 갱신
            cur.execute(f"""
                INSERT INTO weather_station_daily ({columns})
                SELECT {columns}
                FROM staging_weather

                ON CONFLICT (station_id, obs_date)
                DO UPDATE SET {update_clause}

                WHERE ({old_values})
                IS DISTINCT FROM ({new_values})
            """)

            changed = cur.rowcount

            cur.execute("""
                SELECT
                    COUNT(*),
                    MIN(obs_date),
                    MAX(obs_date),
                    COUNT(DISTINCT station_id)
                FROM weather_station_daily
            """)

            total, first_date, last_date, stations = cur.fetchone()

    print(f"[ASOS] 신규 삽입 및 변경: {changed:,}행")
    print(f"[ASOS] DB 전체 데이터: {total:,}행")
    print(f"[ASOS] DB 날짜 범위: {first_date} ~ {last_date}")
    print(f"[ASOS] DB 관측소 수: {stations}곳")


def main():
    start = time.perf_counter()

    print("=" * 50)
    print("ASOS PostgreSQL 데이터 적재 시작")
    print("=" * 50)

    df = prepare_data()
    load_data(df)

    elapsed = time.perf_counter() - start

    print(f"[ASOS] 적재 성공 ({elapsed:.2f}초)")


if __name__ == "__main__":
    main()
