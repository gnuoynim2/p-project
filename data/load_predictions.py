import time
from decimal import Decimal
from datetime import date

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
    "base_date",
    "horizon_days",
    "model",
    "prediction_type"
]

PRICE_COLS = [
    "pred_price",
    "pred_low80",
    "pred_high80",
    "pred_low90",
    "pred_high90",
    "actual_price"
]

COLS = [
    "series_id",
    "base_date",
    "horizon_days",
    "target_date",
    "model",
    *PRICE_COLS,
    "price_unit",
    "prediction_type"
]


def prepare_data(cur, manifest):

    mapping = get_series_mapping(cur)

    df = pd.read_csv(
        result_file(manifest, "prediction_db.csv")
    )

    if manifest.get("snapshot_format") == "backend_export_v1":

        required = {"sid", "run_type"}

        if not required.issubset(df.columns):
            raise ValueError("최신 Export 필수 컬럼 누락")

        if df["run_type"].isna().any():
            raise ValueError("예측 유형 누락")

        if set(df["run_type"]) != {
            manifest["prediction_type"]
        }:
            raise ValueError("Export 예측 유형 불일치")

        if df["sid"].isna().any():
            raise ValueError("예측 SID 누락")

        print("[OK] Export run_type 검증")

    elif "run_type" in df.columns:

        if set(df["run_type"]) != {
            manifest["prediction_type"]
        }:
            raise ValueError("예측 유형 불일치")

    df = map_results(df, mapping, manifest)

    df["prediction_type"] = manifest["prediction_type"]

    if len(df) != manifest["prediction_rows"]:
        raise ValueError("예측 행 수 불일치")

    if df["series_id"].nunique() != manifest["prediction_series"]:
        raise ValueError("예측 시계열 수 불일치")

    if df[COLS].isna().any().any():
        raise ValueError("예측 필수 데이터 결측")

    if df.duplicated(KEYS).any():
        raise ValueError("예측 복합키 중복")

    days = (
        pd.to_datetime(df["target_date"])
        - pd.to_datetime(df["base_date"])
    ).dt.days

    if (days != df["horizon_days"]).any():
        raise ValueError("예측 날짜 불일치")

    if not np.isfinite(df[PRICE_COLS]).all().all():
        raise ValueError("비정상 가격 발견")

    if (df[PRICE_COLS] <= 0).any().any():
        raise ValueError("0 이하 가격 발견")

    invalid = (
        (df["pred_low90"] > df["pred_low80"])
        | (df["pred_low80"] > df["pred_price"])
        | (df["pred_price"] > df["pred_high80"])
        | (df["pred_high80"] > df["pred_high90"])
    )

    if invalid.any():
        raise ValueError("예측 구간 불일치")

    print(f"[PREDICTION] 적재 대상: {len(df):,}행")

    return df[COLS]


def load_data(cur, df, manifest):

    cur.execute("""
        CREATE TEMP TABLE staging_prediction
        (LIKE prediction INCLUDING ALL)
        ON COMMIT DROP
    """)

    with cur.copy("""
        COPY staging_prediction (
            series_id,
            base_date,
            horizon_days,
            target_date,
            model,
            pred_price,
            pred_low80,
            pred_high80,
            pred_low90,
            pred_high90,
            actual_price,
            price_unit,
            prediction_type
        ) FROM STDIN
    """) as copy:

        for row in df.itertuples(index=False, name=None):

            copy.write_row((
                int(row[0]),
                date.fromisoformat(str(row[1])),
                int(row[2]),
                date.fromisoformat(str(row[3])),
                str(row[4]),
                *[
                    Decimal(str(v))
                    for v in row[5:11]
                ],
                str(row[11]),
                str(row[12])
            ))

    cur.execute("ANALYZE staging_prediction")

    cur.execute("""
        LOCK TABLE prediction
        IN SHARE ROW EXCLUSIVE MODE
    """)

    cur.execute("""
        SELECT COUNT(*)
        FROM prediction p
        WHERE p.model = %s
          AND p.prediction_type = %s
          AND NOT EXISTS (
              SELECT 1
              FROM staging_prediction s
              WHERE s.series_id = p.series_id
                AND s.base_date = p.base_date
                AND s.horizon_days = p.horizon_days
                AND s.model = p.model
                AND s.prediction_type = p.prediction_type
          )
    """, (
        manifest["db_model"],
        manifest["prediction_type"]
    ))

    missing = cur.fetchone()[0]

    print(f"[SYNC] 삭제 후보: {missing:,}행")

    if missing:
        raise RuntimeError("기존 예측 데이터 누락")

    cur.execute("""
        INSERT INTO prediction (
            series_id,
            base_date,
            horizon_days,
            target_date,
            model,
            pred_price,
            pred_low80,
            pred_high80,
            pred_low90,
            pred_high90,
            actual_price,
            price_unit,
            prediction_type
        )
        SELECT
            series_id,
            base_date,
            horizon_days,
            target_date,
            model,
            pred_price,
            pred_low80,
            pred_high80,
            pred_low90,
            pred_high90,
            actual_price,
            price_unit,
            prediction_type
        FROM staging_prediction

        ON CONFLICT (
            series_id,
            base_date,
            horizon_days,
            model,
            prediction_type
        )
        DO UPDATE SET
            target_date = EXCLUDED.target_date,
            pred_price = EXCLUDED.pred_price,
            pred_low80 = EXCLUDED.pred_low80,
            pred_high80 = EXCLUDED.pred_high80,
            pred_low90 = EXCLUDED.pred_low90,
            pred_high90 = EXCLUDED.pred_high90,
            actual_price = EXCLUDED.actual_price,
            price_unit = EXCLUDED.price_unit

        WHERE ROW(
            prediction.target_date,
            prediction.pred_price,
            prediction.pred_low80,
            prediction.pred_high80,
            prediction.pred_low90,
            prediction.pred_high90,
            prediction.actual_price,
            prediction.price_unit
        )
        IS DISTINCT FROM ROW(
            EXCLUDED.target_date,
            EXCLUDED.pred_price,
            EXCLUDED.pred_low80,
            EXCLUDED.pred_high80,
            EXCLUDED.pred_low90,
            EXCLUDED.pred_high90,
            EXCLUDED.actual_price,
            EXCLUDED.price_unit
        )
    """)

    changed = cur.rowcount

    cur.execute("""
        SELECT
            COUNT(*),
            COUNT(DISTINCT series_id),
            MIN(base_date),
            MAX(base_date),
            MIN(target_date),
            MAX(target_date)
        FROM prediction
        WHERE model = %s
          AND prediction_type = %s
    """, (
        manifest["db_model"],
        manifest["prediction_type"]
    ))

    stats = cur.fetchone()

    if stats[0] != len(df):
        raise RuntimeError("최종 예측 행 수 불일치")

    if stats[1] != df["series_id"].nunique():
        raise RuntimeError("최종 시계열 수 불일치")

    columns = ", ".join(COLS)

    cur.execute(f"""
        SELECT COUNT(*)
        FROM (
            SELECT {columns}
            FROM staging_prediction

            EXCEPT

            SELECT {columns}
            FROM prediction
            WHERE model = %s
              AND prediction_type = %s
        ) AS diff
    """, (
        manifest["db_model"],
        manifest["prediction_type"]
    ))

    if cur.fetchone()[0] != 0:
        raise RuntimeError("최종 예측 데이터 값 불일치")

    print("[PREDICTION] 최종 데이터 검증 통과")

    return changed, stats


def main():

    start = time.monotonic()

    print("=" * 60)
    print("AI 예측 결과 PostgreSQL 적재 시작")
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
    print(f"[DB] 전체 예측: {stats[0]:,}행")
    print(f"[DB] 예측 시계열: {stats[1]}개")
    print(f"[DB] 기준일: {stats[2]} ~ {stats[3]}")
    print(f"[DB] 대상일: {stats[4]} ~ {stats[5]}")
    print(f"[DB] 모델: {manifest['db_model']}")
    print(f"[DB] 유형: {manifest['prediction_type']}")

    elapsed = time.monotonic() - start

    print(f"LOAD PREDICTIONS SUCCESS ({elapsed:.2f}초)")


if __name__ == "__main__":
    main()
