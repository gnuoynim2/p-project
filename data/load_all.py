
import fcntl
import subprocess
import sys
import time

from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo


BASE_DIR = Path(__file__).resolve().parent
STATE_DIR = BASE_DIR / "state"

LOADERS = [
    ("품목 정보", "load_items.py"),
    ("품목 매핑", "load_market_map.py"),
    ("일별 가격", "load_prices.py"),
    ("기상 관측", "load_asos.py"),
    ("품목별 거래량", "load_trade_items.py"),
    ("산지별 거래량", "load_trade_origin.py")
]


def now():
    return datetime.now(
        ZoneInfo("Asia/Seoul")
    ).strftime("%Y-%m-%d %H:%M:%S")


def run_loaders():

    results = []
    total_start = time.perf_counter()

    # 실행 전 모든 적재 스크립트 존재 여부 확인
    for name, filename in LOADERS:

        path = BASE_DIR / filename

        if not path.is_file():
            raise FileNotFoundError(path)

    for index, (name, filename) in enumerate(
        LOADERS, start=1
    ):

        print("\n" + "=" * 65)

        print(
            f"[{index}/{len(LOADERS)}] "
            f"{name} 적재 시작"
        )

        print(f"[TIME] {now()}")
        print(f"[SCRIPT] {filename}")
        print("=" * 65)

        start = time.perf_counter()

        result = subprocess.run(
            [
                sys.executable,
                "-u",
                str(BASE_DIR / filename)
            ],
            cwd=BASE_DIR,
            check=False
        )

        elapsed = time.perf_counter() - start

        success = result.returncode == 0

        results.append({
            "name": name,
            "filename": filename,
            "success": success,
            "elapsed": elapsed
        })

        if not success:

            print(
                f"[FAIL] {filename}: "
                f"exit code={result.returncode}"
            )

            print(
                "[STOP] 데이터 일관성을 위해 "
                "후속 적재를 중단합니다."
            )

            break

        print(
            f"[OK] {filename} "
            f"({elapsed:.2f}초)"
        )

    print("\n" + "=" * 65)
    print("DB 통합 적재 결과")
    print("=" * 65)

    for result in results:

        status = (
            "SUCCESS"
            if result["success"]
            else "FAIL"
        )

        print(
            f"[{status}] "
            f"{result['name']} | "
            f"{result['elapsed']:.2f}초"
        )

    success_count = sum(
        result["success"]
        for result in results
    )

    total_elapsed = (
        time.perf_counter() - total_start
    )

    print("-" * 65)

    print(
        f"성공: {success_count}/{len(LOADERS)}"
    )

    print(
        f"전체 실행 시간: "
        f"{total_elapsed:.2f}초"
    )

    if success_count != len(LOADERS):

        print("[FAIL] DB 통합 적재 실패")
        return 1

    print("[SUCCESS] DB 통합 적재 완료")

    return 0


def main():

    STATE_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    lock_path = STATE_DIR / "load_all.lock"

    with lock_path.open("a") as lock:

        try:

            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError:

            print(
                "[STOP] DB 적재 작업이 "
                "이미 실행 중입니다."
            )

            return 1

        print("=" * 65)
        print("농산물 데이터 DB 통합 적재")
        print(f"실행 시각: {now()}")
        print("=" * 65)

        return run_loaders()


if __name__ == "__main__":
    sys.exit(main())

