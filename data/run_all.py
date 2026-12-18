from log_config import setup_logging
import argparse
import fcntl
import logging
import subprocess
import sys
import time

from pathlib import Path


BASE = Path(__file__).resolve().parent

LOG_DIR = BASE / "logs"
STATE_DIR = BASE / "state"

LOG_DIR.mkdir(parents=True, exist_ok=True)
STATE_DIR.mkdir(parents=True, exist_ok=True)

LOCK_PATH = STATE_DIR / "run_all.lock"

COLLECTORS = [
    ("KAMIS", "update_kamis.py"),
    ("ASOS", "update_asos.py"),
    ("KATSALE", "update_katsale.py")
]

setup_logging("run_all.log")


def run_all(dry_run=False, skip_cleanup=False):

    start = time.monotonic()
    results = []

    logging.info("=" * 60)
    logging.info("통합 데이터 수집 시작")
    logging.info("Python: %s", sys.executable)
    logging.info("테스트 모드: %s", dry_run)

    for name, filename in COLLECTORS:

        script = BASE / filename
        task_start = time.monotonic()

        logging.info("-" * 60)
        logging.info("%s 실행 시작", name)

        if not script.exists():

            logging.error("파일 없음: %s", filename)

            results.append((name, False, 0))
            continue

        command = [
            sys.executable,
            str(script)
        ]

        if dry_run:
            command.append("--dry-run")

        try:

            result = subprocess.run(
                command,
                cwd=BASE,
                check=False
            )

            success = result.returncode == 0

        except Exception as exc:

            logging.error(
                "%s 실행 오류: %s",
                name,
                type(exc).__name__
            )

            success = False

        elapsed = time.monotonic() - task_start

        results.append(
            (name, success, elapsed)
        )

        logging.info(
            "%s %s · %.1f초",
            name,
            "성공" if success else "실패",
            elapsed
        )

    logging.info("=" * 60)
    logging.info("전체 실행 결과")

    for name, success, elapsed in results:

        logging.info(
            "%-10s %s · %.1f초",
            name,
            "성공" if success else "실패",
            elapsed
        )

    success_count = sum(
        1 for _, success, _ in results
        if success
    )

    logging.info(
        "성공: %d/%d",
        success_count,
        len(COLLECTORS)
    )
    cleanup_success = True

    # 모든 수집기가 성공했을 때만 백업 정리
    if skip_cleanup:
        logging.info("백업 정리 생략: 상위 파이프라인에서 처리")

    elif success_count == len(COLLECTORS):

        logging.info("백업 정리 시작")

        command = [
            sys.executable,
            str(BASE / "cleanup_backups.py")
        ]

        if dry_run:
            command.append("--dry-run")

        try:
            result = subprocess.run(
                command,
                cwd=BASE,
                check=False
            )

            cleanup_success = result.returncode == 0

        except Exception as exc:

            logging.error(
                "백업 정리 오류: %s",
                type(exc).__name__
            )

            cleanup_success = False

        logging.info(
            "백업 정리: %s",
            "성공" if cleanup_success else "실패"
        )

    else:
        logging.warning(
            "수집 실패 항목이 있어 백업 정리 생략"
        )


    logging.info(
        "전체 소요 시간: %.1f초",
        time.monotonic() - start
    )

    logging.info("통합 데이터 수집 종료")
    logging.info("=" * 60)

    return 0 if (
        success_count == len(COLLECTORS)
        and cleanup_success
    ) else 1


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--dry-run",
        action="store_true"
    )

    parser.add_argument(
        "--skip-cleanup",
        action="store_true",
        help="백업 정리 생략"
    )

    args = parser.parse_args()

    # 통합 수집기 중복 실행 방지
    with open(LOCK_PATH, "a") as lock:

        try:

            fcntl.flock(
                lock.fileno(),
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError:

            logging.warning(
                "이미 통합 수집기가 실행 중입니다."
            )

            return 1

        try:

            return run_all(args.dry_run, args.skip_cleanup)

        finally:

            fcntl.flock(
                lock.fileno(),
                fcntl.LOCK_UN
            )


if __name__ == "__main__":
    sys.exit(main())
