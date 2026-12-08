import argparse
import fcntl
import hashlib
import shutil
import subprocess
import sys
import time

from datetime import datetime
from pathlib import Path

import pandas as pd


BASE = Path(__file__).resolve().parent

RAW = BASE / "raw"
DATA = BASE / "data"
STATE = BASE / "state"

WORK = STATE / "preprocessing_work"
WORK_DATA = WORK / "data"

BACKUPS = BASE / "backups" / "preprocessing"

SOURCES = {
    "kamis_bydate.csv": RAW / "kamis/kamis_bydate.csv",
    "asos_daily.csv": RAW / "asos/asos_daily.csv",
    "katsale_items.csv": RAW / "katsale/katsale_items.csv",
    "katsale_origin.csv": RAW / "katsale/katsale_origin.csv"
}

AI_FILES = [
    "preprocess.py",
    "build_dataset.py",
    "train_model.py",
    "schema.sql"
]

OUTPUTS = [
    "clean/series.csv",
    "clean/price_daily.csv",
    "clean/katsale_daily.csv",
    "clean/katsale_origin_daily.csv",
    "clean/weather_daily.csv",
    "clean/season_switch.csv",
    "clean/schema.sql",
    "clean/preprocess_report.txt",
    "train_wholesale.csv.gz",
    "item_map_used.csv",
    "extra_map_used.csv",
    "series_list_wholesale.csv"
]

HORIZONS = [1, 2, 3, 4, 5, 6, 7, 14, 21, 28]


def sha256(path):

    with path.open("rb") as f:
        return hashlib.file_digest(
            f, "sha256"
        ).hexdigest()


def fingerprints():

    paths = list(SOURCES.values())

    paths += [
        BASE / name for name in AI_FILES
    ]

    return {
        str(path): sha256(path)
        for path in paths
    }


def prepare_workspace():

    if WORK.exists():
        shutil.rmtree(WORK)

    WORK_DATA.mkdir(parents=True)

    for name in [
        "preprocess.py",
        "build_dataset.py"
    ]:

        shutil.copy2(
            BASE / name,
            WORK / name
        )

        assert sha256(BASE / name) == sha256(
            WORK / name
        )

    for name, source in SOURCES.items():

        if not source.is_file():
            raise FileNotFoundError(source)

        if source.stat().st_size == 0:
            raise RuntimeError(
                f"빈 원본 파일: {source}"
            )

        shutil.copy2(
            source,
            WORK_DATA / name
        )

        assert sha256(source) == sha256(
            WORK_DATA / name
        )

        print(f"[INPUT OK] {name}")


def run_script(name, *args):

    start = time.monotonic()

    command = [
        sys.executable,
        "-u",
        str(WORK / name),
        *args
    ]

    print("\n[RUN]", " ".join(command))

    subprocess.run(
        command,
        cwd=WORK,
        check=True
    )

    print(
        f"[SUCCESS] {name}: "
        f"{time.monotonic() - start:.2f}초"
    )


def read_csv(root, name):

    path = root / name

    if not path.is_file():
        raise FileNotFoundError(path)

    df = pd.read_csv(
        path,
        low_memory=False
    )

    if df.empty:
        raise RuntimeError(
            f"빈 결과물: {name}"
        )

    return df


def check_keys(df, keys, name):

    if df[keys].isna().any().any():
        raise RuntimeError(
            f"식별 키 NULL: {name}"
        )

    if df.duplicated(keys).any():
        raise RuntimeError(
            f"식별 키 중복: {name}"
        )


def check_positive(df, column, name):

    import numpy as np

    values = pd.to_numeric(
        df[column],
        errors="raise"
    )

    if (
        not np.isfinite(values).all()
        or (values <= 0).any()
    ):
        raise RuntimeError(
            f"유효하지 않은 가격: {name}"
        )


def validate_clean(root):

    series = read_csv(
        root, "clean/series.csv"
    )

    prices = read_csv(
        root, "clean/price_daily.csv"
    )

    check_keys(
        series,
        ["series_id"],
        "series"
    )

    check_keys(
        series,
        ["market", "sid"],
        "series"
    )

    check_keys(
        prices,
        ["series_id", "date"],
        "price_daily"
    )

    check_positive(
        prices, "price", "price_daily"
    )

    if not set(prices["series_id"]).issubset(
        set(series["series_id"])
    ):
        raise RuntimeError(
            "가격 데이터 시계열 매핑 실패"
        )

    agri = series[
        series["group"] == "농산"
    ].copy()

    if agri.empty:
        raise RuntimeError(
            "농산물 시계열 없음"
        )

    agri_prices = prices.merge(
        agri[["series_id", "market", "sid"]],
        on="series_id",
        how="inner",
        validate="many_to_one"
    )

    check_keys(
        agri_prices,
        ["market", "sid", "date"],
        "농산물 가격"
    )

    weather = read_csv(
        root, "clean/weather_daily.csv"
    )

    check_keys(
        weather,
        ["region_group", "date"],
        "weather_daily"
    )

    trades = read_csv(
        root, "clean/katsale_daily.csv"
    )

    origins = read_csv(
        root, "clean/katsale_origin_daily.csv"
    )

    # lcls, scls는 원본 코드에서 NULL 허용
    if trades.duplicated(
        ["date", "lcls", "mcls", "scls"]
    ).any():
        raise RuntimeError(
            "품목별 거래 키 중복"
        )

    if origins.duplicated(
        ["date", "lcls", "mcls", "region_group"]
    ).any():
        raise RuntimeError(
            "산지별 거래 키 중복"
        )

    print(f"[CLEAN] 전체 시계열: {len(series):,}")
    print(f"[CLEAN] 농산물 시계열: {len(agri):,}")
    print(f"[CLEAN] 전체 가격: {len(prices):,}")
    print(f"[CLEAN] 농산물 가격: {len(agri_prices):,}")
    print(f"[CLEAN] 기상: {len(weather):,}")
    print(f"[CLEAN] 품목별 거래: {len(trades):,}")
    print(f"[CLEAN] 산지별 거래: {len(origins):,}")

    return agri, agri_prices


def validate_training(root, agri):

    train = read_csv(
        root, "train_wholesale.csv.gz"
    )

    series_list = read_csv(
        root, "series_list_wholesale.csv"
    )

    item_map = read_csv(
        root, "item_map_used.csv"
    )

    extra_map = read_csv(
        root, "extra_map_used.csv"
    )

    check_keys(
        train,
        ["series_id", "date"],
        "train"
    )

    check_keys(
        train,
        ["sid", "date"],
        "train sid"
    )

    check_positive(
        train, "price", "train"
    )

    wholesale = agri[
        agri["market"] == "도매"
    ]

    valid_pairs = set(
        wholesale[
            ["series_id", "sid"]
        ].itertuples(index=False, name=None)
    )

    train_pairs = set(
        train[
            ["series_id", "sid"]
        ].itertuples(index=False, name=None)
    )

    if not train_pairs.issubset(valid_pairs):
        raise RuntimeError(
            "도매 농산물 시계열 매핑 실패"
        )

    check_keys(
        series_list,
        ["series_id"],
        "series_list"
    )

    check_keys(
        series_list,
        ["sid"],
        "series_list"
    )

    list_pairs = set(
        series_list[
            ["series_id", "sid"]
        ].itertuples(index=False, name=None)
    )

    if list_pairs != train_pairs:
        raise RuntimeError(
            "학습 시계열 목록 불일치"
        )

    map_keys = [
        "item_name", "series", "category"
    ]

    check_keys(
        item_map, map_keys, "item_map"
    )

    expected_map = set(
        series_list[map_keys].itertuples(
            index=False, name=None
        )
    )

    actual_map = set(
        item_map[map_keys].itertuples(
            index=False, name=None
        )
    )

    if actual_map != expected_map:
        raise RuntimeError(
            "품목 매핑 목록 불일치"
        )

    check_keys(
        extra_map, ["sid"], "extra_map"
    )

    if set(extra_map["sid"]) != set(
        series_list["sid"]
    ):
        raise RuntimeError(
            "추가 매핑 목록 불일치"
        )

    for h in HORIZONS:

        column = f"y{h}"

        if column not in train.columns:
            raise RuntimeError(
                f"학습 정답 컬럼 누락: {column}"
            )

        labeled = train[
            train[column].notna()
        ]

        if labeled.empty:
            raise RuntimeError(
                f"학습 정답 없음: {column}"
            )

        check_positive(
            labeled, column, "train"
        )

        print(
            f"[LABEL] {column}: "
            f"{len(labeled):,}행"
        )

    print(f"[TRAIN] 전체 행: {len(train):,}")
    print(f"[TRAIN] 컬럼: {len(train.columns)}")
    print(f"[TRAIN] 시계열: {train['sid'].nunique()}")
    print(
        f"[TRAIN] 기간: "
        f"{train['date'].min()} ~ "
        f"{train['date'].max()}"
    )

    return train


def preserve_keys(old, new, keys, name):

    old_keys = pd.MultiIndex.from_frame(
        old[keys]
    )

    new_keys = pd.MultiIndex.from_frame(
        new[keys]
    )

    missing = old_keys.difference(new_keys)

    print(
        f"[PRESERVE] {name}: "
        f"기존 {len(old_keys):,}개 / "
        f"누락 {len(missing):,}개"
    )

    if len(missing):

        print(missing[:10].tolist())

        raise RuntimeError(
            f"기존 데이터 키 손실: {name}"
        )


def validate_previous(agri, prices, train):

    old_agri, old_prices = validate_clean(DATA)

    old_train = read_csv(
        DATA, "train_wholesale.csv.gz"
    )

    preserve_keys(
        old_agri,
        agri,
        ["market", "sid"],
        "농산물 시계열"
    )

    preserve_keys(
        old_prices,
        prices,
        ["market", "sid", "date"],
        "농산물 가격"
    )

    preserve_keys(
        old_train,
        train,
        ["sid", "date"],
        "학습 데이터"
    )

    missing_columns = (
        set(old_train.columns)
        - set(train.columns)
    )

    if missing_columns:
        raise RuntimeError(
            f"기존 학습 컬럼 누락: {missing_columns}"
        )


def publish():

    stamp = datetime.now().strftime(
        "%Y%m%d_%H%M%S_%f"
    )

    backup = BACKUPS / stamp

    # 기존 결과물 전체 백업
    for name in OUTPUTS:

        source = DATA / name
        target = backup / name

        target.parent.mkdir(
            parents=True, exist_ok=True
        )

        shutil.copy2(source, target)

    print(f"[BACKUP] {backup}")

    replaced = []

    try:

        for name in OUTPUTS:

            source = WORK_DATA / name
            target = DATA / name

            temp = target.with_name(
                target.name + ".tmp"
            )

            shutil.copy2(source, temp)

            if sha256(source) != sha256(temp):
                raise RuntimeError(
                    f"복사 무결성 실패: {name}"
                )

            temp.replace(target)
            replaced.append(name)

        for name in OUTPUTS:

            if sha256(DATA / name) != sha256(
                WORK_DATA / name
            ):
                raise RuntimeError(
                    f"최종 파일 불일치: {name}"
                )

    except Exception:

        print("[ROLLBACK] 기존 결과물 복원")

        for name in reversed(replaced):

            target = DATA / name

            temp = target.with_name(
                target.name + ".restore"
            )

            shutil.copy2(
                backup / name,
                temp
            )

            temp.replace(target)

        raise

    print("[PUBLISH] 결과물 반영 성공")


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="전처리 및 검증만 실행하고 기존 결과 유지"
    )

    args = parser.parse_args()

    start = time.monotonic()

    STATE.mkdir(
        parents=True, exist_ok=True
    )

    with (STATE / "preprocessing.lock").open("a") as lock:

        fcntl.flock(
            lock,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

        before = fingerprints()

        print("=" * 60)
        print("민영이 전처리 자동화 시작")
        print("=" * 60)

        print("\n[1/6] 독립 작업 공간 준비")
        prepare_workspace()

        print("\n[2/6] 원본 전처리 실행")
        run_script("preprocess.py")

        print("\n[3/6] 전처리 결과 검증")
        agri, prices = validate_clean(WORK_DATA)

        print("\n[4/6] 도매 학습 데이터 생성")
        run_script(
            "build_dataset.py",
            "--target",
            "wholesale"
        )

        print("\n[5/6] 학습 데이터 및 기존 키 검증")

        train = validate_training(
            WORK_DATA, agri
        )

        validate_previous(
            agri, prices, train
        )

        for name in OUTPUTS:

            path = WORK_DATA / name

            if (
                not path.is_file()
                or path.stat().st_size == 0
            ):
                raise RuntimeError(
                    f"결과물 누락: {name}"
                )

        if before != fingerprints():
            raise RuntimeError(
                "실행 중 원본 CSV 또는 AI 코드 변경"
            )

        for name, source in SOURCES.items():

            if sha256(WORK_DATA / name) != before[
                str(source)
            ]:
                raise RuntimeError(
                    f"작업용 원본 변경: {name}"
                )

        print("[INTEGRITY] 원본 무결성 검사 통과")

        print("\n[6/6] 결과물 반영")

        if args.dry_run:

            print(
                "[DRY RUN] 기존 결과물 변경 없음"
            )

        else:

            publish()

        print(
            f"\n처리 시간: "
            f"{time.monotonic() - start:.2f}초"
        )

        if args.dry_run:
            print("PREPROCESSING DRY RUN SUCCESS")
        else:
            print("PREPROCESSING SUCCESS")


if __name__ == "__main__":
    main()
