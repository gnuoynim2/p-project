
import hashlib
import shutil
import subprocess
import sys
import time
import fcntl

from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd


BASE_DIR = Path(__file__).resolve().parent

PREPROCESS_DIR = BASE_DIR / "preprocessing"
WORK_DIR = PREPROCESS_DIR / "data"
BUILD_SCRIPT = PREPROCESS_DIR / "build_dataset.py"

PROCESSED_DIR = BASE_DIR / "processed"
DAILY_DIR = PROCESSED_DIR / "daily"

BACKUP_DIR = BASE_DIR / "backups" / "preprocessing"
STATE_DIR = BASE_DIR / "state"

TRAIN_PATH = DAILY_DIR / "train_daily.csv"
MAP_PATH = PROCESSED_DIR / "item_map_used.csv"

CATEGORIES = [
    "식량작물",
    "채소류",
    "특용작물",
    "과일류"
]

SOURCE_FILES = {
    "kamis_bydate.csv":
        BASE_DIR / "raw/kamis/kamis_bydate.csv",

    "katsale_items.csv":
        BASE_DIR / "raw/katsale/katsale_items.csv",

    "katsale_origin.csv":
        BASE_DIR / "raw/katsale/katsale_origin.csv",

    "asos_daily.csv":
        BASE_DIR / "raw/asos/asos_daily.csv"
}

OUTPUT_FILES = [
    "train_daily.csv.gz",
    "item_map_used.csv",
    "extra_map_used.csv",
    "series_list.csv"
]


def file_hash(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def prepare_environment():

    for directory in [
        WORK_DIR,
        DAILY_DIR,
        BACKUP_DIR,
        STATE_DIR
    ]:
        directory.mkdir(
            parents=True,
            exist_ok=True
        )

    if not BUILD_SCRIPT.is_file():
        raise FileNotFoundError(BUILD_SCRIPT)

    for name, source in SOURCE_FILES.items():

        if not source.is_file():
            raise FileNotFoundError(source)

        if source.stat().st_size == 0:
            raise ValueError(
                f"빈 원본 파일: {source}"
            )

        link = WORK_DIR / name

        if link.is_symlink():

            if link.resolve() != source.resolve():
                raise ValueError(
                    f"잘못된 심볼릭 링크: {link}"
                )

        elif link.exists():

            raise ValueError(
                f"링크 위치에 일반 파일 존재: {link}"
            )

        else:
            link.symlink_to(source)

        print(f"[LINK] {name}: OK")


def run_build():

    before_hash = file_hash(BUILD_SCRIPT)

    # 이전 실행 결과가 신규 결과로 오인되지 않도록 제거
    for name in OUTPUT_FILES:

        path = WORK_DIR / name

        if path.is_symlink():
            raise ValueError(
                f"출력 위치에 심볼릭 링크 존재: {path}"
            )

        if path.exists():
            path.unlink()

    print("[BUILD] 기존 전처리 코드 실행")

    subprocess.run(
        [sys.executable, "-u", str(BUILD_SCRIPT)],
        cwd=PREPROCESS_DIR,
        check=True
    )

    after_hash = file_hash(BUILD_SCRIPT)

    if before_hash != after_hash:
        raise RuntimeError(
            "전처리 원본 코드 변경 감지"
        )

    for name in OUTPUT_FILES:

        path = WORK_DIR / name

        if not path.is_file():
            raise FileNotFoundError(path)

        if path.stat().st_size == 0:
            raise ValueError(
                f"빈 결과 파일: {path}"
            )

    print("[BUILD] 전처리 결과 생성 완료")
    print("[BUILD] 원본 코드 변경 없음")


def prepare_results():

    train = pd.read_csv(
        WORK_DIR / "train_daily.csv.gz",
        low_memory=False
    )

    mapping = pd.read_csv(
        WORK_DIR / "item_map_used.csv",
        dtype=str
    )

    print(
        f"[FILTER] 전체 데이터: "
        f"{len(train):,}행"
    )

    train = train[
        train["category"].isin(CATEGORIES)
    ].copy()

    mapping = mapping[
        mapping["category"].isin(CATEGORIES)
    ].copy()

    if train.empty or mapping.empty:
        raise ValueError(
            "농산물 필터링 결과가 비어 있습니다."
        )

    required = [
        "date",
        "sid",
        "item_name",
        "series",
        "category",
        "unit",
        "price",
        "kind_used"
    ]

    if train[required].isna().any().any():
        raise ValueError(
            "필수 데이터 결측치 발견"
        )

    if train.duplicated(["sid", "date"]).any():
        raise ValueError(
            "시계열 및 날짜 중복 발견"
        )

    pd.to_datetime(
        train["date"],
        format="%Y-%m-%d",
        errors="raise"
    )

    if not (
        train["price"].gt(0)
        & train["price"].lt(float("inf"))
    ).all():
        raise ValueError(
            "비정상 가격 발견"
        )

    if mapping[
        ["item_name", "series", "category", "how"]
    ].isna().any().any():
        raise ValueError(
            "품목 매핑 필수값 누락"
        )

    mapping_sid = (
        mapping["item_name"]
        + "|"
        + mapping["series"]
    )

    if mapping_sid.duplicated().any():
        raise ValueError(
            "품목 매핑 중복 발견"
        )

    if set(mapping_sid) != set(train["sid"]):
        raise ValueError(
            "전처리 시계열과 매핑 불일치"
        )

    if TRAIN_PATH.exists():

        old = pd.read_csv(
            TRAIN_PATH,
            usecols=["sid", "date", "category"]
        )

        old = old[
            old["category"].isin(CATEGORIES)
        ]

        old_keys = set(
            zip(old["sid"], old["date"])
        )

        new_keys = set(
            zip(train["sid"], train["date"])
        )

        removed = old_keys - new_keys

        print(
            f"[CHECK] 기존 농산물: "
            f"{len(old):,}행"
        )

        print(
            f"[CHECK] 신규 키: "
            f"{len(new_keys - old_keys):,}개"
        )

        print(
            f"[CHECK] 삭제된 키: "
            f"{len(removed):,}개"
        )

        if removed:
            raise ValueError(
                "기존 데이터 키 삭제 감지: "
                "수동 검토 필요"
            )

    print(
        f"[FILTER] 농산물 데이터: "
        f"{len(train):,}행"
    )

    print(
        f"[FILTER] 품목 수: "
        f"{train['item_name'].nunique()}개"
    )

    print(
        f"[FILTER] 시계열 수: "
        f"{train['sid'].nunique()}개"
    )

    print(
        f"[FILTER] 날짜 범위: "
        f"{train['date'].min()} ~ "
        f"{train['date'].max()}"
    )

    print(
        f"[FILTER] 매핑: {len(mapping)}개"
    )

    train = train.sort_values(
        ["sid", "date"]
    )

    mapping = mapping.sort_values(
        ["category", "item_name", "series"]
    )

    return train, mapping


def publish_results(train, mapping):

    stamp = datetime.now(
        ZoneInfo("Asia/Seoul")
    ).strftime("%Y%m%d_%H%M%S_%f")

    backup = BACKUP_DIR / stamp
    backup.mkdir()

    targets = [
        (TRAIN_PATH, train),
        (MAP_PATH, mapping)
    ]

    temporary = {}
    saved = {}
    replaced = []

    try:

        # 기존 결과 백업
        for path, df in targets:

            if path.exists():

                backup_file = backup / path.name

                shutil.copy2(
                    path, backup_file
                )

                saved[path] = backup_file

            tmp = path.with_name(
                path.name + ".tmp"
            )

            temporary[path] = tmp

            df.to_csv(
                tmp,
                index=False,
                encoding="utf-8"
            )

        # 모든 임시 파일 생성 성공 후 교체
        for path, df in targets:

            temporary[path].replace(path)
            replaced.append(path)

            print(f"[SAVE] {path}")

    except Exception:

        # 교체 중 오류가 발생하면 기존 결과 복원
        for path in reversed(replaced):

            if path in saved:

                restore = path.with_name(
                    path.name + ".restore"
                )

                shutil.copy2(
                    saved[path], restore
                )

                restore.replace(path)

            else:
                path.unlink(missing_ok=True)

        raise

    finally:

        for tmp in temporary.values():
            tmp.unlink(missing_ok=True)

    print(f"[BACKUP] {backup}")
    print("[SAVE] 전처리 결과 갱신 완료")


def main():

    start = time.perf_counter()

    print("=" * 60)
    print("농산물 전처리 자동화")
    print("=" * 60)

    STATE_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    lock_path = STATE_DIR / "preprocessing.lock"

    with lock_path.open("a") as lock:

        try:
            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError:

            raise RuntimeError(
                "전처리 작업이 이미 실행 중입니다."
            )

        prepare_environment()

        run_build()

        train, mapping = prepare_results()

        publish_results(train, mapping)

    elapsed = time.perf_counter() - start

    print(
        f"[SUCCESS] 전처리 자동화 완료 "
        f"({elapsed:.2f}초)"
    )


if __name__ == "__main__":
    main()
