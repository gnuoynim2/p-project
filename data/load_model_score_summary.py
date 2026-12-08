import numpy as np
import pandas as pd

from load_ai_common import result_file
from load_model_scores import decimal_or_none


KEYS = [
    "scope_type",
    "scope_id",
    "horizon_days",
    "model",
    "period"
]

VALUES = [
    "mape",
    "baseline_mape",
    "direction_hit",
    "n",
    "coverage80",
    "coverage90",
    "range_width80"
]

COLS = KEYS + VALUES


def require(condition, message):

    if not condition:
        raise ValueError(message)


def prepare_data(cur, manifest):

    # 기존 테스트 스냅샷에는 요약 성능 없음
    if manifest.get("snapshot_format") != "backend_export_v1":

        print("[SUMMARY] 기존 형식: 요약 성능 없음")

        return pd.DataFrame(columns=COLS)

    df = pd.read_csv(
        result_file(manifest, "model_score_db.csv")
    )

    required = set(COLS) | {
        "series_id",
        "sid",
        "category"
    }

    require(
        required.issubset(df.columns),
        "요약 성능 필수 컬럼 누락"
    )

    require(
        set(df["scope_type"]) == {
            "ITEM", "CATEGORY", "ALL"
        },
        "성능 평가 범위 오류"
    )

    df = df.loc[
        df["scope_type"].isin(["ALL", "CATEGORY"])
    ].copy()

    require(
        len(df) == manifest["summary_rows"],
        "요약 성능 행 수 불일치"
    )

    require(
        df[["series_id", "sid"]].isna().all().all(),
        "요약 성능에 시계열 ID 존재"
    )

    require(
        set(df["model"]) == {
            manifest["source_model"]
        },
        "요약 성능 모델명 불일치"
    )

    require(
        set(df["period"]) == set(manifest["periods"]),
        "요약 성능 평가 기간 불일치"
    )

    require(
        set(df["horizon_days"]) == set(manifest["horizons"]),
        "요약 성능 예측 기간 불일치"
    )

    all_mask = df["scope_type"].eq("ALL")
    category_mask = df["scope_type"].eq("CATEGORY")

    require(
        df.loc[all_mask, "scope_id"].isna().all(),
        "전체 평가 scope_id 오류"
    )

    require(
        df.loc[category_mask, "scope_id"].notna().all(),
        "부류별 scope_id 누락"
    )

    require(
        df.loc[category_mask, "scope_id"].eq(
            df.loc[category_mask, "category"]
        ).all(),
        "부류별 scope_id 불일치"
    )

    # PostgreSQL 복합키에는 NULL을 사용할 수 없음
    df.loc[all_mask, "scope_id"] = "전체"

    require(
        df["scope_id"].str.len().between(1, 50).all(),
        "scope_id 길이 오류"
    )

    df["model"] = manifest["db_model"]

    required_values = [
        c for c in COLS
        if c != "direction_hit"
    ]

    require(
        not df[required_values].isna().any().any(),
        "요약 성능 필수 데이터 누락"
    )

    require(
        not df.duplicated(KEYS).any(),
        "요약 성능 복합키 중복"
    )

    for col in [
        "mape",
        "baseline_mape",
        "range_width80"
    ]:

        values = df[col]

        require(
            np.isfinite(values).all()
            and values.ge(0).all(),
            f"성능 값 오류: {col}"
        )

    for col in [
        "direction_hit",
        "coverage80",
        "coverage90"
    ]:

        values = df[col].dropna()

        require(
            np.isfinite(values).all()
            and values.between(0, 100).all(),
            f"백분율 오류: {col}"
        )

    require(
        df["coverage80"].le(df["coverage90"]).all(),
        "예측 구간 적중률 순서 오류"
    )

    require(
        np.isfinite(df["n"]).all()
        and df["n"].gt(0).all()
        and df["n"].mod(1).eq(0).all(),
        "평가 표본 수 오류"
    )

    # 전체 평가와 부류별 평가 표본 수 일치 확인
    all_counts = df.loc[all_mask].set_index(
        ["period", "horizon_days"]
    )["n"].sort_index()

    category_counts = df.loc[category_mask].groupby(
        ["period", "horizon_days"]
    )["n"].sum().sort_index()

    pd.testing.assert_series_equal(
        all_counts,
        category_counts,
        check_dtype=False,
        check_names=False
    )

    # 시험 기간 전체 표본 수와 예측 행 수 비교
    test_count = df.loc[
        all_mask & df["period"].eq(manifest["period"]),
        "n"
    ].sum()

    require(
        int(test_count) == manifest["prediction_rows"],
        "전체 시험 평가 표본 수 불일치"
    )

    print(f"[SUMMARY] 적재 대상: {len(df):,}행")
    print("[SUMMARY] 전체 평가:", int(all_mask.sum()))
    print("[SUMMARY] 부류별 평가:", int(category_mask.sum()))
    print("[SUMMARY] 시험 평가 표본:", int(test_count))

    return df[COLS].copy()


def load_data(cur, df, manifest):

    if manifest.get("snapshot_format") != "backend_export_v1":

        if not df.empty:
            raise ValueError("기존 스냅샷 요약 데이터 오류")

        print("[SUMMARY] 요약 성능 적재 생략")

        return 0, 0

    require(
        len(df) == manifest["summary_rows"],
        "요약 성능 적재 행 수 오류"
    )

    columns = ", ".join(COLS)
    keys = ", ".join(KEYS)

    assignments = ", ".join(
        f"{col} = EXCLUDED.{col}"
        for col in VALUES
    )

    old_values = ", ".join(
        f"model_score_summary.{col}"
        for col in VALUES
    )

    new_values = ", ".join(
        f"EXCLUDED.{col}"
        for col in VALUES
    )

    cur.execute("""
        CREATE TEMP TABLE staging_model_score_summary
        (LIKE model_score_summary INCLUDING ALL)
        ON COMMIT DROP
    """)

    with cur.copy(f"""
        COPY staging_model_score_summary ({columns})
        FROM STDIN
    """) as copy:

        for row in df.itertuples(
            index=False,
            name=None
        ):

            copy.write_row((
                str(row[0]),
                str(row[1]),
                int(row[2]),
                str(row[3]),
                str(row[4]),
                decimal_or_none(row[5]),
                decimal_or_none(row[6]),
                decimal_or_none(row[7]),
                int(row[8]),
                decimal_or_none(row[9]),
                decimal_or_none(row[10]),
                decimal_or_none(row[11])
            ))

    cur.execute("""
        ANALYZE staging_model_score_summary
    """)

    cur.execute("""
        LOCK TABLE prediction IN SHARE MODE
    """)

    cur.execute("""
        LOCK TABLE model_score_summary
        IN SHARE ROW EXCLUSIVE MODE
    """)

    # 실제 DB 예측 데이터와 시험 평가 표본 수 비교
    cur.execute("""
        WITH prediction_counts AS (

            SELECT
                'ALL'::text AS scope_type,
                '전체'::text AS scope_id,
                p.horizon_days,
                COUNT(*) AS n
            FROM prediction p
            WHERE p.model = %s
              AND p.prediction_type = %s
            GROUP BY p.horizon_days

            UNION ALL

            SELECT
                'CATEGORY'::text AS scope_type,
                s.category::text AS scope_id,
                p.horizon_days,
                COUNT(*) AS n
            FROM prediction p
            JOIN series s
              ON s.series_id = p.series_id
            WHERE p.model = %s
              AND p.prediction_type = %s
            GROUP BY s.category, p.horizon_days

        ), score_counts AS (

            SELECT
                scope_type,
                scope_id,
                horizon_days,
                n
            FROM staging_model_score_summary
            WHERE period = %s

        )
        SELECT COUNT(*)
        FROM score_counts s
        FULL OUTER JOIN prediction_counts p
          ON s.scope_type = p.scope_type
         AND s.scope_id = p.scope_id
         AND s.horizon_days = p.horizon_days
        WHERE s.n IS DISTINCT FROM p.n
    """, (
        manifest["db_model"],
        manifest["prediction_type"],
        manifest["db_model"],
        manifest["prediction_type"],
        manifest["period"]
    ))

    mismatch = cur.fetchone()[0]

    print(
        f"[SUMMARY] 평가 표본 수 불일치: {mismatch}건"
    )

    if mismatch:
        raise RuntimeError("요약 평가 표본 수 불일치")

    # 기존 데이터 누락 방지
    cur.execute("""
        SELECT COUNT(*)
        FROM model_score_summary m
        WHERE m.model = %s
          AND NOT EXISTS (
              SELECT 1
              FROM staging_model_score_summary s
              WHERE s.scope_type = m.scope_type
                AND s.scope_id = m.scope_id
                AND s.horizon_days = m.horizon_days
                AND s.model = m.model
                AND s.period = m.period
          )
    """, (manifest["db_model"],))

    missing = cur.fetchone()[0]

    print(f"[SYNC] 삭제 후보: {missing:,}행")

    if missing:
        raise RuntimeError("기존 요약 성능 데이터 누락")

    # 신규 삽입 또는 실제 변경된 값만 갱신
    cur.execute(f"""
        INSERT INTO model_score_summary ({columns})

        SELECT {columns}
        FROM staging_model_score_summary

        ON CONFLICT ({keys})
        DO UPDATE SET {assignments}

        WHERE ROW({old_values})
        IS DISTINCT FROM ROW({new_values})
    """)

    changed = cur.rowcount

    # 최종 행 수 확인
    cur.execute("""
        SELECT COUNT(*)
        FROM model_score_summary
        WHERE model = %s
    """, (manifest["db_model"],))

    total = cur.fetchone()[0]

    if total != len(df):
        raise RuntimeError("최종 요약 성능 행 수 불일치")

    # 적재된 모든 값 비교
    cur.execute(f"""
        SELECT COUNT(*)
        FROM (
            SELECT {columns}
            FROM staging_model_score_summary

            EXCEPT

            SELECT {columns}
            FROM model_score_summary
            WHERE model = %s
        ) AS diff
    """, (manifest["db_model"],))

    if cur.fetchone()[0]:
        raise RuntimeError("최종 요약 성능 값 불일치")

    print("[SUMMARY] 최종 데이터 검증 통과")
    print(f"[SUMMARY] 신규/변경: {changed:,}행")
    print(f"[SUMMARY] 최종 데이터: {total:,}행")

    return changed, total
