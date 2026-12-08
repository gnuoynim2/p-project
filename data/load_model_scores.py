import time
from decimal import Decimal

import pandas as pd
import numpy as np

from db_config import get_connection

from load_ai_common import (
    verify_snapshot,
    check_database,
    get_series_mapping,
    map_results,
    result_file
)


KEYS = [
    "series_id",
    "horizon_days",
    "model",
    "period"
]

VALUES = [
    "mape",
    "direction_hit",
    "n",
    "coverage80",
    "coverage90",
    "baseline_mape",
    "range_width80"
]

COLS = KEYS + VALUES


def prepare_data(cur, manifest):

    mapping = get_series_mapping(cur)

    df = pd.read_csv(
        result_file(manifest, "model_score_db.csv")
    )

    is_backend_export = (
        manifest.get("snapshot_format")
        == "backend_export_v1"
    )

    if is_backend_export:

        required_columns = {
            "scope_type",
            "scope_id",
            "sid",
            "baseline_mape",
            "range_width80"
        }

        if not required_columns.issubset(df.columns):
            raise ValueError("최신 성능 Export 컬럼 누락")

        if set(df["scope_type"]) != {
            "ITEM", "CATEGORY", "ALL"
        }:
            raise ValueError("성능 평가 범위 오류")

        df = df.loc[
            df["scope_type"].eq("ITEM")
        ].copy()

        if df["series_id"].isna().any():
            raise ValueError("품목별 시계열 ID 누락")

        if not df["series_id"].mod(1).eq(0).all():
            raise ValueError("시계열 ID 정수 변환 오류")

        df["series_id"] = df["series_id"].astype(int)

        if not pd.to_numeric(
            df["scope_id"], errors="raise"
        ).eq(df["series_id"]).all():
            raise ValueError("품목 scope_id 불일치")

        if df["baseline_mape"].isna().any():
            raise ValueError("baseline_mape 누락")

        print("[OK] 품목별 ITEM 성능 분리")

    else:

        # 기존 테스트 결과에는 신규 지표가 없음
        for col in ["baseline_mape", "range_width80"]:

            if col not in df.columns:
                df[col] = None

    df = map_results(df, mapping, manifest)

    if len(df) != manifest["score_rows"]:
        raise ValueError("성능 데이터 행 수 불일치")

    required = [
        c for c in COLS
        if c not in {
            "direction_hit",
            "baseline_mape",
            "range_width80"
        }
    ]

    if df[required].isna().any().any():
        raise ValueError("필수 성능 데이터 결측")

    if df.duplicated(KEYS).any():
        raise ValueError("성능 복합키 중복")

    if set(df["period"]) != {manifest["period"]}:
        raise ValueError("평가 기간 불일치")

    if not np.isfinite(df["mape"]).all():
        raise ValueError("비정상 MAPE")

    if (df["mape"] < 0).any():
        raise ValueError("음수 MAPE")

    for col in [
        "baseline_mape",
        "range_width80"
    ]:

        values = pd.to_numeric(
            df[col].dropna(),
            errors="raise"
        )

        if not np.isfinite(values).all():
            raise ValueError(f"비정상 성능 값: {col}")

        if not values.ge(0).all():
            raise ValueError(f"음수 성능 값: {col}")

    if not np.isfinite(df["n"]).all():
        raise ValueError("비정상 표본 수")

    if (
        (df["n"] <= 0)
        | (df["n"] % 1 != 0)
    ).any():
        raise ValueError("잘못된 평가 표본 수")

    for col in [
        "direction_hit",
        "coverage80",
        "coverage90"
    ]:

        values = df[col].dropna()

        if not np.isfinite(values).all():
            raise ValueError(f"비정상 성능 값: {col}")

        if not values.between(0, 100).all():
            raise ValueError(f"성능 범위 오류: {col}")

    if (df["coverage80"] > df["coverage90"]).any():
        raise ValueError("예측 구간 포함률 오류")

    print(f"[SCORE] 적재 대상: {len(df):,}행")

    print(
        "[SCORE] 방향 적중률 NULL:",
        df["direction_hit"].isna().sum()
    )

    return df[COLS]


def decimal_or_none(value):

    if pd.isna(value):
        return None

    return Decimal(str(value))


def load_data(cur, df, manifest):

    cur.execute("""
        CREATE TEMP TABLE staging_model_score
        (LIKE model_score INCLUDING ALL)
        ON COMMIT DROP
    """)

    with cur.copy("""
        COPY staging_model_score (
            series_id,
            horizon_days,
            model,
            period,
            mape,
            direction_hit,
            n,
            coverage80,
            coverage90,
            baseline_mape,
            range_width80
        ) FROM STDIN
    """) as copy:

        for row in df.itertuples(
            index=False,
            name=None
        ):

            copy.write_row((
                int(row[0]),
                int(row[1]),
                str(row[2]),
                str(row[3]),
                decimal_or_none(row[4]),
                decimal_or_none(row[5]),
                int(row[6]),
                decimal_or_none(row[7]),
                decimal_or_none(row[8]),
                decimal_or_none(row[9]),
                decimal_or_none(row[10])
            ))

    cur.execute("ANALYZE staging_model_score")

    # 예측 결과와 성능 데이터의 일관성 보호
    cur.execute("""
        LOCK TABLE prediction IN SHARE MODE
    """)

    cur.execute("""
        LOCK TABLE model_score
        IN SHARE ROW EXCLUSIVE MODE
    """)

    # 예측 결과의 실제 표본 수 검증
    cur.execute("""
        WITH prediction_counts AS (
            SELECT
                series_id,
                horizon_days,
                COUNT(*) AS n
            FROM prediction
            WHERE model = %s
              AND prediction_type = %s
            GROUP BY series_id, horizon_days
        )
        SELECT COUNT(*)
        FROM staging_model_score s
        FULL OUTER JOIN prediction_counts p
          ON s.series_id = p.series_id
         AND s.horizon_days = p.horizon_days
        WHERE s.n IS DISTINCT FROM p.n
           OR s.series_id IS NULL
           OR p.series_id IS NULL
    """, (
        manifest["db_model"],
        manifest["prediction_type"]
    ))

    mismatch = cur.fetchone()[0]

    print(f"[SCORE] 평가 표본 수 불일치: {mismatch}건")

    if mismatch:
        raise RuntimeError("예측 및 성능 표본 수 불일치")

    # 기존 데이터 누락 방지
    cur.execute("""
        SELECT COUNT(*)
        FROM model_score m
        WHERE m.model = %s
          AND NOT EXISTS (
              SELECT 1
              FROM staging_model_score s
              WHERE s.series_id = m.series_id
                AND s.horizon_days = m.horizon_days
                AND s.model = m.model
                AND s.period = m.period
          )
    """, (manifest["db_model"],))

    missing = cur.fetchone()[0]

    print(f"[SYNC] 삭제 후보: {missing:,}행")

    if missing:
        raise RuntimeError("기존 모델 성능 데이터 누락")

    cur.execute("""
        INSERT INTO model_score (
            series_id,
            horizon_days,
            model,
            period,
            mape,
            direction_hit,
            n,
            coverage80,
            coverage90,
            baseline_mape,
            range_width80
        )
        SELECT
            series_id,
            horizon_days,
            model,
            period,
            mape,
            direction_hit,
            n,
            coverage80,
            coverage90,
            baseline_mape,
            range_width80
        FROM staging_model_score

        ON CONFLICT (
            series_id,
            horizon_days,
            model,
            period
        )
        DO UPDATE SET
            mape = EXCLUDED.mape,
            direction_hit = EXCLUDED.direction_hit,
            n = EXCLUDED.n,
            coverage80 = EXCLUDED.coverage80,
            coverage90 = EXCLUDED.coverage90,
            baseline_mape = EXCLUDED.baseline_mape,
            range_width80 = EXCLUDED.range_width80

        WHERE ROW(
            model_score.mape,
            model_score.direction_hit,
            model_score.n,
            model_score.coverage80,
            model_score.coverage90,
            model_score.baseline_mape,
            model_score.range_width80
        )
        IS DISTINCT FROM ROW(
            EXCLUDED.mape,
            EXCLUDED.direction_hit,
            EXCLUDED.n,
            EXCLUDED.coverage80,
            EXCLUDED.coverage90,
            EXCLUDED.baseline_mape,
            EXCLUDED.range_width80
        )
    """)

    changed = cur.rowcount

    cur.execute("""
        SELECT
            COUNT(*),
            COUNT(DISTINCT series_id),
            SUM(n),
            COUNT(*) FILTER (
                WHERE direction_hit IS NULL
            ),
            AVG(mape),
            AVG(direction_hit),
            AVG(coverage80),
            AVG(coverage90)
        FROM model_score
        WHERE model = %s
    """, (manifest["db_model"],))

    stats = cur.fetchone()

    if stats[0] != len(df):
        raise RuntimeError("최종 성능 행 수 불일치")

    if stats[1] != df["series_id"].nunique():
        raise RuntimeError("최종 시계열 수 불일치")

    if stats[2] != int(df["n"].sum()):
        raise RuntimeError("최종 표본 수 불일치")

    if stats[3] != int(df["direction_hit"].isna().sum()):
        raise RuntimeError("NULL 개수 불일치")

    columns = ", ".join(COLS)

    cur.execute(f"""
        SELECT COUNT(*)
        FROM (
            SELECT {columns}
            FROM staging_model_score

            EXCEPT

            SELECT {columns}
            FROM model_score
            WHERE model = %s
        ) AS diff
    """, (manifest["db_model"],))

    if cur.fetchone()[0] != 0:
        raise RuntimeError("최종 성능 데이터 값 불일치")

    print("[SCORE] 최종 데이터 검증 통과")

    return changed, stats


def main():

    start = time.monotonic()

    print("=" * 60)
    print("AI 모델 성능 PostgreSQL 적재 시작")
    print("=" * 60)

    manifest = verify_snapshot()

    with get_connection() as conn:


        with conn.cursor() as cur:

            check_database(cur)

            df = prepare_data(cur, manifest)

            changed, stats = load_data(
                cur, df, manifest
            )

    print(f"[DB] 신규/변경: {changed:,}행")
    print(f"[DB] 전체 성능 데이터: {stats[0]:,}행")
    print(f"[DB] 평가 시계열: {stats[1]}개")
    print(f"[DB] 평가 표본 수: {stats[2]:,}개")
    print(f"[DB] 방향 적중률 NULL: {stats[3]}개")

    print(f"[DB] 평균 MAPE: {stats[4]:.2f}%")
    print(f"[DB] 평균 방향 적중률: {stats[5]:.2f}%")
    print(f"[DB] 평균 coverage80: {stats[6]:.2f}%")
    print(f"[DB] 평균 coverage90: {stats[7]:.2f}%")

    elapsed = time.monotonic() - start

    print(f"LOAD MODEL SCORES SUCCESS ({elapsed:.2f}초)")


if __name__ == "__main__":
    main()
