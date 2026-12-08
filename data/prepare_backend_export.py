import argparse
import hashlib
import json
import shutil

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from load_ai_common import HORIZONS, sha256


FILES = [
    "prediction_db.csv",
    "model_score_db.csv",
    "series_mapping.csv"
]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_export(source):

    manifest = json.loads(
        (source / "manifest.json").read_text(
            encoding="utf-8"
        )
    )

    require(
        set(manifest["files"]) == set(FILES),
        "Export 파일 구성 오류"
    )

    frames = {}
    hashes = {}

    for name in FILES:

        path = source / name
        info = manifest["files"][name]

        hashes[name] = sha256(path)

        require(
            hashes[name] == info["sha256"],
            f"해시 불일치: {name}"
        )

        frames[name] = pd.read_csv(path)

        require(
            len(frames[name]) == info["rows"],
            f"행 수 불일치: {name}"
        )

    p = frames["prediction_db.csv"]
    s = frames["model_score_db.csv"]
    m = frames["series_mapping.csv"]

    # 1. 시계열 매핑 검증
    mapping = m[[
        "series_id",
        "sid",
        "price_unit",
        "category"
    ]].copy()

    require(
        not mapping.isna().any().any(),
        "시계열 필수 정보 누락"
    )

    require(
        mapping["series_id"].is_unique,
        "시계열 ID 중복"
    )

    require(
        mapping["sid"].is_unique,
        "SID 중복"
    )

    require(
        len(mapping) == manifest["n_series"],
        "시계열 개수 불일치"
    )

    mapping["market"] = "도매"

    # 2. 예측 결과 검증
    require(
        not p.isna().any().any(),
        "예측 데이터 결측치"
    )

    require(
        set(p["run_type"]) == {"BACKTEST"},
        "BACKTEST 이외의 결과 발견"
    )

    require(
        p["model"].nunique() == 1,
        "복수 모델 발견"
    )

    model = str(p["model"].iloc[0])

    require(
        set(s["model"]) == {model},
        "성능 데이터 모델명 불일치"
    )

    horizons = sorted(
        int(h) for h in p["horizon_days"].unique()
    )

    require(
        set(horizons) == HORIZONS
        and horizons == sorted(manifest["horizons_days"]),
        "예측 기간 불일치"
    )

    require(
        set(manifest["bands"]) == {80, 90},
        "예측 구간 설정 오류"
    )

    require(
        manifest["interval_check"]["violations"] == 0
        and manifest["interval_check"]["fixed_on_export"] == 0,
        "미해결 예측 구간 오류 또는 임시 보정 발견"
    )

    keys = [
        "series_id",
        "base_date",
        "horizon_days",
        "model",
        "run_type"
    ]

    require(
        not p.duplicated(keys).any(),
        "예측 복합키 중복"
    )

    base = pd.to_datetime(
        p["base_date"], errors="raise"
    )

    target = pd.to_datetime(
        p["target_date"], errors="raise"
    )

    require(
        (target - base).dt.days.eq(
            p["horizon_days"]
        ).all(),
        "예측 대상 날짜 불일치"
    )

    prices = [
        "pred_price",
        "pred_low80",
        "pred_high80",
        "pred_low90",
        "pred_high90",
        "actual_price"
    ]

    require(
        np.isfinite(p[prices].to_numpy()).all(),
        "비정상 가격 발견"
    )

    require(
        p[prices].gt(0).all().all(),
        "0 이하 가격 발견"
    )

    require(
        (
            p["pred_low90"].le(p["pred_low80"])
            & p["pred_low80"].le(p["pred_price"])
            & p["pred_price"].le(p["pred_high80"])
            & p["pred_high80"].le(p["pred_high90"])
        ).all(),
        "예측 구간 불일치"
    )

    # 3. 예측 결과와 시계열 매핑 교차 검증
    pm = p.merge(
        mapping,
        on="series_id",
        how="left",
        suffixes=("", "_expected"),
        validate="many_to_one",
        indicator=True
    )

    require(
        pm["_merge"].eq("both").all(),
        "예측 시계열 매핑 실패"
    )

    require(
        pm["sid"].eq(pm["sid_expected"]).all(),
        "예측 SID 불일치"
    )

    require(
        pm["price_unit"].eq(
            pm["price_unit_expected"]
        ).all(),
        "예측 가격 단위 불일치"
    )

    # 4. 모델 성능 분류
    require(
        set(s["scope_type"]) == {
            "ITEM", "CATEGORY", "ALL"
        },
        "평가 범위 오류"
    )

    require(
        set(s["period"]) == {
            "검증 2024", "시험 2025~"
        },
        "평가 기간 오류"
    )

    require(
        set(s["horizon_days"]) == set(horizons),
        "성능 예측 기간 불일치"
    )

    item = s.loc[
        s["scope_type"].eq("ITEM")
    ].copy()

    summary = s.loc[
        s["scope_type"].ne("ITEM")
    ].copy()

    require(
        set(item["period"]) == {"시험 2025~"},
        "품목별 평가 기간 오류"
    )

    require(
        item["series_id"].notna().all(),
        "품목별 시계열 ID 누락"
    )

    require(
        item["series_id"].mod(1).eq(0).all(),
        "정수가 아닌 시계열 ID"
    )

    item["series_id"] = (
        item["series_id"].astype(int)
    )

    require(
        pd.to_numeric(
            item["scope_id"], errors="raise"
        ).eq(item["series_id"]).all(),
        "품목별 scope_id 불일치"
    )

    im = item.merge(
        mapping,
        on="series_id",
        how="left",
        suffixes=("", "_expected"),
        validate="many_to_one",
        indicator=True
    )

    require(
        im["_merge"].eq("both").all(),
        "성능 시계열 매핑 실패"
    )

    require(
        im["sid"].eq(im["sid_expected"]).all(),
        "성능 SID 불일치"
    )

    require(
        im["category"].eq(
            im["category_expected"]
        ).all(),
        "성능 부류 불일치"
    )

    # 5. 성능 지표 범위 검증
    required_metrics = [
        "mape",
        "baseline_mape",
        "coverage80",
        "coverage90",
        "n"
    ]

    require(
        not s[required_metrics].isna().any().any(),
        "필수 성능 지표 누락"
    )

    for col in [
        "mape",
        "baseline_mape",
        "range_width80"
    ]:

        values = s[col].dropna()

        require(
            np.isfinite(values).all()
            and values.ge(0).all(),
            f"성능 지표 범위 오류: {col}"
        )

    for col in [
        "direction_hit",
        "coverage80",
        "coverage90"
    ]:

        values = s[col].dropna()

        require(
            np.isfinite(values).all()
            and values.between(0, 100).all(),
            f"백분율 범위 오류: {col}"
        )

    require(
        s["n"].gt(0).all()
        and s["n"].mod(1).eq(0).all(),
        "평가 표본 수 오류"
    )

    require(
        s["coverage80"].le(s["coverage90"]).all(),
        "예측 구간 적중률 순서 오류"
    )

    # 6. 요약 성능 데이터 검증
    all_rows = summary[
        summary["scope_type"].eq("ALL")
    ]

    category_rows = summary[
        summary["scope_type"].eq("CATEGORY")
    ]

    require(
        summary[["series_id", "sid"]]
        .isna().all().all(),
        "요약 성능에 품목 ID 존재"
    )

    require(
        all_rows["scope_id"].isna().all(),
        "전체 평가 scope_id 오류"
    )

    require(
        category_rows["scope_id"].notna().all()
        and category_rows["scope_id"].eq(
            category_rows["category"]
        ).all(),
        "부류별 평가 scope_id 오류"
    )

    require(
        summary["range_width80"].notna().all(),
        "요약 성능 구간 폭 누락"
    )

    summary.loc[
        summary["scope_type"].eq("ALL"),
        "scope_id"
    ] = "전체"

    require(
        not summary.duplicated([
            "scope_type",
            "scope_id",
            "horizon_days",
            "model",
            "period"
        ]).any(),
        "요약 성능 복합키 중복"
    )

    # 7. 품목별 평가 표본 수 교차 검증
    score_keys = [
        "series_id",
        "horizon_days",
        "model"
    ]

    counts = p.groupby(
        score_keys
    ).size().reset_index(name="expected_n")

    check = item.merge(
        counts,
        on=score_keys,
        how="outer",
        validate="one_to_one",
        indicator=True
    )

    require(
        check["_merge"].eq("both").all(),
        "예측 및 품목별 성능 구성 불일치"
    )

    require(
        check["n"].eq(check["expected_n"]).all(),
        "품목별 평가 표본 수 불일치"
    )

    # 8. 전체 및 부류별 평가 표본 수 검증
    test_summary = summary[
        summary["period"].eq("시험 2025~")
    ]

    for scope, cols in [
        ("ALL", ["horizon_days"]),
        ("CATEGORY", ["category", "horizon_days"])
    ]:

        expected = pm.groupby(
            cols
        ).size().reset_index(name="expected_n")

        actual = test_summary[
            test_summary["scope_type"].eq(scope)
        ]

        checked = actual.merge(
            expected,
            on=cols,
            how="outer",
            validate="one_to_one",
            indicator=True
        )

        require(
            checked["_merge"].eq("both").all()
            and checked["n"].eq(
                checked["expected_n"]
            ).all(),
            f"요약 평가 표본 수 불일치: {scope}"
        )

    print("[OK] Export 파일 무결성")
    print("[OK] 예측 가격 및 예측 구간")
    print("[OK] SID 및 가격 단위 교차 검증")
    print("[OK] 모델 성능 지표 범위")
    print("[OK] 평가 표본 수 교차 검증")

    print("[AI] 시계열:", len(mapping))
    print("[AI] 예측:", len(p))
    print("[AI] 품목별 성능:", len(item))
    print("[AI] 요약 성능:", len(summary))

    return manifest, hashes, mapping, p, item, summary


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)

    args = parser.parse_args()

    source = Path(args.source).resolve()
    output = Path(args.output).resolve()

    if output.exists():
        raise FileExistsError(output)

    manifest_hash = sha256(
        source / "manifest.json"
    )

    (
        original,
        hashes,
        mapping,
        p,
        item,
        summary
    ) = validate_export(source)

    fingerprint = hashlib.sha256(
        json.dumps(
            hashes, sort_keys=True
        ).encode()
    ).hexdigest()

    source_model = str(p["model"].iloc[0])

    db_model = (
        f"{source_model}_{fingerprint[:12]}"
    )

    require(
        len(db_model) <= 60,
        "DB 모델명 길이 초과"
    )

    output.parent.mkdir(
        parents=True, exist_ok=True
    )

    temp = output.with_name(
        output.name + ".tmp"
    )

    temp.mkdir()

    try:

        results = temp / "results"
        snapshot = temp / "snapshot"

        results.mkdir()
        snapshot.mkdir()

        for name in FILES:

            shutil.copy2(
                source / name,
                results / name
            )

            require(
                sha256(results / name) == hashes[name],
                f"복사 파일 해시 불일치: {name}"
            )

        shutil.copy2(
            source / "manifest.json",
            results / "export_manifest.json"
        )

        require(
            sha256(
                results / "export_manifest.json"
            ) == manifest_hash,
            "원본 manifest 불일치"
        )

        mapping.to_csv(
            snapshot / "series_mapping.csv",
            index=False
        )

        snapshot_hashes = {}

        for path in sorted(temp.rglob("*")):

            if path.is_file():

                snapshot_hashes[
                    path.relative_to(temp).as_posix()
                ] = sha256(path)

        manifest = {
            "snapshot_format": "backend_export_v1",
            "snapshot_created_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "target": "wholesale",
            "source_model": source_model,
            "db_model": db_model,
            "prediction_type": "BACKTEST",
            "result_dir": "results",
            "period": "시험 2025~",
            "periods": sorted(
                summary["period"].unique().tolist()
            ),
            "horizons": sorted(
                int(h) for h in p["horizon_days"].unique()
            ),
            "bands": [80, 90],
            "prediction_rows": len(p),
            "prediction_series": int(
                p["series_id"].nunique()
            ),
            "mapping_rows": len(mapping),
            "score_rows": len(item),
            "summary_rows": len(summary),
            "source_fingerprint": fingerprint,
            "source_exported_at": original["exported_at"],
            "mapping_source": "series_mapping.csv",
            "hashes": snapshot_hashes
        }

        (snapshot / "manifest.json").write_text(
            json.dumps(
                manifest,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

        (snapshot / "SHA256SUMS").write_text(
            "".join(
                f"{value}  {name}\n"
                for name, value
                in snapshot_hashes.items()
            ),
            encoding="utf-8"
        )

        for name, expected in hashes.items():

            require(
                sha256(source / name) == expected,
                f"원본 파일 변경 감지: {name}"
            )

        require(
            sha256(source / "manifest.json")
            == manifest_hash,
            "원본 manifest 변경 감지"
        )

        temp.rename(output)

    except BaseException:

        shutil.rmtree(temp)
        raise

    print("\n[OK] AI IMPORT SNAPSHOT SUCCESS")
    print("DB 모델:", db_model)
    print("저장 경로:", output)


if __name__ == "__main__":
    main()
