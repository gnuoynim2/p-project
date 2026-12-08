import hashlib
import json
from pathlib import Path

import pandas as pd


BASE_DIR = Path(__file__).resolve().parent

RUN_DIR = BASE_DIR / "state" / "ai_test"
SNAPSHOT_DIR = RUN_DIR / "snapshot"


def configure_run(run_dir):

    global RUN_DIR, SNAPSHOT_DIR

    RUN_DIR = Path(run_dir).expanduser().resolve()
    SNAPSHOT_DIR = RUN_DIR / "snapshot"

    if not RUN_DIR.is_dir():
        raise FileNotFoundError(RUN_DIR)


def result_file(manifest, filename):

    return RUN_DIR / manifest["result_dir"] / filename


HORIZONS = {1, 2, 3, 4, 5, 6, 7, 14, 21, 28}


def sha256(path):

    h = hashlib.sha256()

    with path.open("rb") as f:

        for chunk in iter(
            lambda: f.read(1024 * 1024),
            b""
        ):
            h.update(chunk)

    return h.hexdigest()


def verify_snapshot():

    manifest_path = SNAPSHOT_DIR / "manifest.json"

    if not manifest_path.is_file():
        raise FileNotFoundError(manifest_path)

    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8")
    )

    if manifest["target"] != "wholesale":
        raise ValueError("도매 모델이 아닙니다")

    if manifest["prediction_type"] != "BACKTEST":
        raise ValueError("BACKTEST 결과가 아닙니다")

    horizons = manifest["horizons"]

    if (
        not horizons
        or len(horizons) != len(set(horizons))
        or not set(horizons).issubset(HORIZONS)
    ):
        raise ValueError("예측 기간 오류")

    if set(manifest["bands"]) != {80, 90}:
        raise ValueError("예측 구간 설정 오류")

    for key in ["source_model", "db_model"]:
        if not isinstance(manifest[key], str):
            raise ValueError(f"모델명 오류: {key}")

        if not manifest[key].strip():
            raise ValueError(f"빈 모델명: {key}")

    for key in [
        "prediction_rows",
        "prediction_series",
        "score_rows"
    ]:
        if type(manifest[key]) is not int or manifest[key] <= 0:
            raise ValueError(f"행 수 오류: {key}")

    # 기존 테스트 스냅샷과의 호환성 유지
    if "result_dir" not in manifest:

        if manifest["db_model"] != (
            "LightGBM version_8_fast_h7_test"
        ):
            raise ValueError("결과 폴더 정보 누락")

        manifest["result_dir"] = "results_wholesale_version_8"

    if "period" not in manifest:

        if manifest["db_model"] != (
            "LightGBM version_8_fast_h7_test"
        ):
            raise ValueError("평가 기간 정보 누락")

        manifest["period"] = "시험 2025~"

    result_dir = Path(manifest["result_dir"])

    if (
        result_dir.is_absolute()
        or ".." in result_dir.parts
        or not result_dir.parts
    ):
        raise ValueError("잘못된 결과 폴더")

    required = {
        "snapshot/series_mapping.csv",
        (result_dir / "prediction_db.csv").as_posix(),
        (result_dir / "model_score_db.csv").as_posix()
    }

    snapshot_format = manifest.get("snapshot_format")

    if snapshot_format not in (
        None, "backend_export_v1"
    ):
        raise ValueError("지원하지 않는 스냅샷 형식")

    if snapshot_format == "backend_export_v1":

        required.update({
            (result_dir / "export_manifest.json").as_posix(),
            (result_dir / "series_mapping.csv").as_posix()
        })

        for key in ["mapping_rows", "summary_rows"]:

            if (
                type(manifest[key]) is not int
                or manifest[key] <= 0
            ):
                raise ValueError(f"행 수 오류: {key}")

        if set(manifest["periods"]) != {
            "검증 2024", "시험 2025~"
        }:
            raise ValueError("평가 기간 구성 오류")

        if manifest["prediction_series"] > manifest["mapping_rows"]:
            raise ValueError("예측 시계열 개수 오류")

    if not required.issubset(manifest["hashes"]):
        raise ValueError("필수 스냅샷 파일 누락")

    for name, expected in manifest["hashes"].items():

        relative = Path(name)

        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"잘못된 파일 경로: {name}")

        path = RUN_DIR / relative

        if not path.resolve().is_relative_to(RUN_DIR):
            raise ValueError(f"외부 파일 참조: {name}")

        if not path.is_file():
            raise FileNotFoundError(path)

        if path.is_symlink():
            raise ValueError(f"심볼릭 링크 발견: {name}")

        if sha256(path) != expected:
            raise ValueError(f"파일 해시 불일치: {name}")

    if snapshot_format == "backend_export_v1":

        from prepare_backend_export import validate_export

        original, hashes, mapping, p, item, summary = (
            validate_export(RUN_DIR / result_dir)
        ) if (
            RUN_DIR / result_dir / "manifest.json"
        ).is_file() else validate_backend_snapshot(
            manifest, result_dir
        )

        if (
            len(mapping) != manifest["mapping_rows"]
            or len(p) != manifest["prediction_rows"]
            or p["series_id"].nunique() != manifest["prediction_series"]
            or len(item) != manifest["score_rows"]
            or len(summary) != manifest["summary_rows"]
        ):
            raise ValueError("스냅샷 행 수 불일치")

        if set(p["model"]) != {manifest["source_model"]}:
            raise ValueError("스냅샷 모델명 불일치")

        fingerprint = hashlib.sha256(
            json.dumps(hashes, sort_keys=True).encode()
        ).hexdigest()

        if fingerprint != manifest["source_fingerprint"]:
            raise ValueError("Export fingerprint 불일치")

        expected_model = (
            f"{manifest['source_model']}_{fingerprint[:12]}"
        )

        if manifest["db_model"] != expected_model:
            raise ValueError("DB 모델 식별자 불일치")

        saved_mapping = pd.read_csv(
            SNAPSHOT_DIR / "series_mapping.csv"
        )

        pd.testing.assert_frame_equal(
            saved_mapping.reset_index(drop=True),
            mapping.reset_index(drop=True)
        )

    print(
        f"[AI] 스냅샷 무결성 검사 통과: "
        f"{len(manifest['hashes'])}개 파일"
    )

    print(f"[AI] 결과 경로: {RUN_DIR}")
    print(f"[AI] 모델: {manifest['db_model']}")
    print(f"[AI] 예측 기간: {horizons}")

    return manifest


def validate_backend_snapshot(manifest, result_dir):

    import shutil
    import tempfile

    from prepare_backend_export import validate_export

    source = RUN_DIR / result_dir

    with tempfile.TemporaryDirectory(
        prefix="ai_export_verify_"
    ) as temp:

        root = Path(temp)

        for name in [
            "prediction_db.csv",
            "model_score_db.csv",
            "series_mapping.csv"
        ]:
            shutil.copy2(
                source / name,
                root / name
            )

        shutil.copy2(
            source / "export_manifest.json",
            root / "manifest.json"
        )

        return validate_export(root)


def check_database(cur):

    cur.execute("SELECT current_database()")

    name = cur.fetchone()[0]

    if name != "gallae_v3":
        raise RuntimeError(
            f"허용되지 않은 DB: {name}"
        )

    cur.execute("SET LOCAL lock_timeout = '10s'")
    cur.execute("SET LOCAL statement_timeout = '300s'")

    print(f"[AI] 연결 DB: {name}")


def get_series_mapping(cur):

    source = pd.read_csv(
        SNAPSHOT_DIR / "series_mapping.csv",
        dtype={
            "series_id": "int64",
            "market": str,
            "sid": str,
            "price_unit": str
        },
        keep_default_na=False
    )

    if source.empty:
        raise ValueError("시계열 매핑 파일이 비어 있음")

    if source["series_id"].duplicated().any():
        raise ValueError("AI 시계열 ID 중복")

    if source.duplicated(["market", "sid"]).any():
        raise ValueError("AI 시계열 복합키 중복")

    if set(source["market"]) != {"도매"}:
        raise ValueError("도매 이외의 시계열 발견")

    if source[["sid", "price_unit"]].eq("").any().any():
        raise ValueError("필수 시계열 정보 누락")

    source = source.rename(columns={
        "series_id": "source_series_id"
    })

    cur.execute("""
        SELECT series_id, market, sid
        FROM series
        WHERE market = '도매'
          AND "group" = '농산'
    """)

    db = pd.DataFrame(
        cur.fetchall(),
        columns=[
            "db_series_id",
            "market",
            "sid"
        ]
    )

    mapping = source.merge(
        db,
        on=["market", "sid"],
        how="left",
        validate="one_to_one"
    )

    if mapping["db_series_id"].isna().any():
        missing = mapping.loc[
            mapping["db_series_id"].isna(),
            "sid"
        ].tolist()

        raise ValueError(
            f"DB 시계열 매핑 실패: {missing}"
        )

    mapping["db_series_id"] = (
        mapping["db_series_id"].astype(int)
    )

    print(f"[AI] 시계열 매핑 성공: {len(mapping)}개")

    return mapping


def map_results(df, mapping, manifest):

    if df.empty:
        raise ValueError("AI 결과 데이터 없음")

    if set(df["model"]) != {manifest["source_model"]}:
        raise ValueError("원본 모델명 불일치")

    if set(df["horizon_days"]) != set(
        manifest["horizons"]
    ):
        raise ValueError("예측 기간 불일치")

    if not set(df["horizon_days"]).issubset(HORIZONS):
        raise ValueError("허용되지 않은 예측 기간")

    result = df.rename(columns={
        "series_id": "source_series_id"
    }).merge(
        mapping[[
            "source_series_id",
            "db_series_id",
            "price_unit",
            "sid"
        ]].rename(columns={
            "price_unit": "expected_price_unit",
            "sid": "expected_sid"
        }),
        on="source_series_id",
        how="left",
        validate="many_to_one"
    )

    if result["db_series_id"].isna().any():
        raise ValueError("AI 결과 ID 매핑 실패")

    if manifest.get("snapshot_format") == "backend_export_v1":

        if "sid" not in result.columns:
            raise ValueError("AI 결과 SID 누락")

    if "sid" in result.columns:

        if not result["sid"].eq(
            result["expected_sid"]
        ).all():
            raise ValueError("AI 결과 SID 불일치")

    if "price_unit" in result.columns:

        if (
            result["price_unit"]
            != result["expected_price_unit"]
        ).any():
            raise ValueError("예측 가격 단위 불일치")

    result["series_id"] = (
        result["db_series_id"].astype(int)
    )

    result["model"] = manifest["db_model"]

    return result
