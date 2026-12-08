import argparse
import hashlib
import json
import shutil
import subprocess

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from load_ai_common import HORIZONS, sha256


FILES = [
    "prediction_db.csv",
    "model_score_db.csv",
    "predictions_test.csv",
    "predictions_valid.csv",
    "metrics_by_item.csv"
]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)

    args = parser.parse_args()

    source = Path(args.source).resolve()
    output = Path(args.output).resolve()

    if output.exists():
        raise FileExistsError(
            f"이미 존재하는 스냅샷: {output}"
        )

    original_hashes = {
        name: sha256(source / name)
        for name in FILES
    }

    p = pd.read_csv(source / "prediction_db.csv")
    s = pd.read_csv(source / "model_score_db.csv")
    t = pd.read_csv(source / "predictions_test.csv")
    v = pd.read_csv(source / "predictions_valid.csv")
    m = pd.read_csv(source / "metrics_by_item.csv")

    require(not p.empty, "예측 결과 없음")
    require(not s.empty, "성능 결과 없음")

    require(
        not p.isna().any().any(),
        "예측 결과 결측치 발견"
    )

    require(
        len(p["model"].unique()) == 1,
        "복수 모델 발견"
    )

    source_model = str(p["model"].iloc[0])

    require(
        set(s["model"]) == {source_model},
        "모델명 불일치"
    )

    horizons = sorted(
        int(h) for h in p["horizon_days"].unique()
    )

    require(
        set(horizons).issubset(HORIZONS),
        "지원하지 않는 예측 기간"
    )

    require(
        set(s["horizon_days"]) == set(horizons),
        "성능 평가 기간 불일치"
    )

    require(
        s["period"].nunique() == 1
        and not s["period"].isna().any(),
        "평가 기간 오류"
    )

    period = str(s["period"].iloc[0])

    # 학습 당시 시계열 매핑 복원
    cols = ["series_id", "sid", "price_unit"]

    tm = t[cols].drop_duplicates()
    mm = m[cols].drop_duplicates()

    require(
        not tm.isna().any().any(),
        "시계열 매핑 결측"
    )

    require(
        not tm["series_id"].duplicated().any(),
        "시계열 ID 중복"
    )

    require(
        not tm["sid"].duplicated().any(),
        "SID 중복"
    )

    require(
        set(map(tuple, tm.to_numpy()))
        == set(map(tuple, mm.to_numpy())),
        "시험 및 성능 매핑 불일치"
    )

    require(
        set(p["series_id"]) == set(tm["series_id"]),
        "예측 시계열 불일치"
    )

    require(
        set(s["series_id"]) == set(tm["series_id"]),
        "성능 시계열 불일치"
    )

    combined = pd.concat([
        tm[["series_id", "sid"]],
        v[["series_id", "sid"]]
    ]).drop_duplicates()

    require(
        not combined["series_id"].duplicated().any()
        and not combined["sid"].duplicated().any(),
        "검증 데이터 시계열 충돌"
    )

    mapping = tm.copy()
    mapping["market"] = "도매"

    mapping = mapping[[
        "series_id",
        "market",
        "sid",
        "price_unit"
    ]].sort_values("series_id")

    # 상세 예측값 교차 검증
    renamed = t.rename(columns={
        "date": "base_date",
        "h": "horizon_days",
        "pred": "pred_price",
        "actual": "actual_price",
        "low80": "pred_low80",
        "high80": "pred_high80",
        "low90": "pred_low90",
        "high90": "pred_high90"
    })

    keys = [
        "series_id",
        "base_date",
        "horizon_days"
    ]

    compare_cols = keys + [
        "target_date",
        "pred_price",
        "actual_price",
        "pred_low80",
        "pred_high80",
        "pred_low90",
        "pred_high90",
        "price_unit"
    ]

    require(
        not p.duplicated(keys).any(),
        "예측 복합키 중복"
    )

    pd.testing.assert_frame_equal(
        p[compare_cols].sort_values(keys).reset_index(drop=True),
        renamed[compare_cols].sort_values(keys).reset_index(drop=True),
        check_dtype=False,
        check_exact=True
    )

    # 예측 결과와 평가 표본 수 검증
    score_keys = ["series_id", "horizon_days", "model"]

    counts = p.groupby(
        score_keys
    ).size().reset_index(name="expected_n")

    check = s.merge(
        counts,
        on=score_keys,
        how="outer",
        validate="one_to_one",
        indicator=True
    )

    require(
        check["_merge"].eq("both").all(),
        "평가 시계열 불일치"
    )

    require(
        check["n"].eq(check["expected_n"]).all(),
        "평가 표본 수 불일치"
    )

    # 상세 성능 지표 교차 검증
    score_check = s.merge(
        m.rename(columns={
            "h": "horizon_days",
            "행": "expected_n",
            "MAPE_LightGBM": "expected_mape",
            "80%적중": "expected_coverage80",
            "90%적중": "expected_coverage90"
        }),
        on=["series_id", "horizon_days"],
        how="outer",
        validate="one_to_one",
        indicator=True
    )

    require(
        score_check["_merge"].eq("both").all(),
        "상세 성능 시계열 불일치"
    )

    for col in ["n", "mape", "coverage80", "coverage90"]:
        require(
            score_check[col].eq(
                score_check[f"expected_{col}"]
            ).all(),
            f"상세 성능 지표 불일치: {col}"
        )

    print("[OK] 예측 및 성능 교차 검증 완료")

    # 결과 파일 내용 기반 고유 모델 식별자
    fingerprint = hashlib.sha256(
        json.dumps(
            original_hashes,
            sort_keys=True
        ).encode()
    ).hexdigest()

    db_model = f"{source_model}_{fingerprint[:12]}"

    # 원본 파일 변경 여부 확인
    for name in FILES:
        require(
            sha256(source / name) == original_hashes[name],
            f"원본 파일 변경 감지: {name}"
        )

    # Git 출처 기록
    git_commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"],
        cwd=source,
        text=True
    ).strip()

    output.parent.mkdir(parents=True, exist_ok=True)

    temp = output.with_name(output.name + ".tmp")

    if temp.exists():
        raise FileExistsError(temp)

    temp.mkdir()

    try:

        result_dir = temp / "results"
        snapshot_dir = temp / "snapshot"

        result_dir.mkdir()
        snapshot_dir.mkdir()

        for name in FILES:

            shutil.copy2(
                source / name,
                result_dir / name
            )

            require(
                sha256(result_dir / name)
                == original_hashes[name],
                f"복사 파일 불일치: {name}"
            )

        mapping.to_csv(
            snapshot_dir / "series_mapping.csv",
            index=False
        )

        hashes = {
            f"results/{name}": sha256(result_dir / name)
            for name in FILES
        }

        hashes["snapshot/series_mapping.csv"] = sha256(
            snapshot_dir / "series_mapping.csv"
        )

        manifest = {
            "snapshot_created_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "target": "wholesale",
            "source_model": source_model,
            "db_model": db_model,
            "prediction_type": "BACKTEST",
            "result_dir": "results",
            "period": period,
            "horizons": horizons,
            "bands": [80, 90],
            "prediction_rows": len(p),
            "prediction_series": len(mapping),
            "score_rows": len(s),
            "source_git_commit": git_commit,
            "source_fingerprint": fingerprint,
            "mapping_source": "predictions_test.csv",
            "hashes": hashes
        }

        (snapshot_dir / "manifest.json").write_text(
            json.dumps(
                manifest,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

        (snapshot_dir / "SHA256SUMS").write_text(
            "".join(
                f"{value}  {name}\n"
                for name, value in hashes.items()
            ),
            encoding="utf-8"
        )

        temp.rename(output)

    except Exception:

        shutil.rmtree(temp)
        raise

    print("\n" + "=" * 60)
    print("AI IMPORT SNAPSHOT SUCCESS")
    print("=" * 60)

    print("경로:", output)
    print("원본 모델:", source_model)
    print("DB 모델:", db_model)
    print("예측 기간:", horizons)
    print("시계열:", len(mapping))
    print("예측 결과:", f"{len(p):,}행")
    print("성능 결과:", f"{len(s):,}행")
    print("해시 검증 파일:", len(hashes))


if __name__ == "__main__":
    main()
