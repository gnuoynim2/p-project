from log_config import setup_logging
import argparse
import logging
import re
import shutil

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


BASE = Path(__file__).resolve().parent

BACKUP_DIR = BASE / "backups"
LOG_DIR = BASE / "logs"

KST = ZoneInfo("Asia/Seoul")

DAILY_DAYS = 7
MONTHLY_MONTHS = 3

COLLECTORS = [
    "kamis",
    "asos",
    "katsale",
    "wipan",
    "preprocessing"
]

LOG_DIR.mkdir(parents=True, exist_ok=True)

setup_logging("cleanup.log")


# 백업 이름에서 생성 날짜 추출
def backup_time(path):

    match = re.search(
        r"(\d{8}_\d{6}_\d{6})",
        path.name
    )

    if not match:
        return None

    try:
        return datetime.strptime(
            match.group(1),
            "%Y%m%d_%H%M%S_%f"
        ).replace(tzinfo=KST)

    except ValueError:
        return None


# 백업 용량 계산
def get_size(path):

    if path.is_file():
        return path.stat().st_size

    return sum(
        p.stat().st_size
        for p in path.rglob("*")
        if p.is_file() and not p.is_symlink()
    )


def cleanup(dry_run=False):

    now = datetime.now(KST)

    daily_cutoff = now - timedelta(days=DAILY_DAYS)

    current_month = now.year * 12 + now.month

    monthly_cutoff = (
        current_month - MONTHLY_MONTHS + 1
    )

    deleted_count = 0
    deleted_size = 0

    logging.info("=" * 60)
    logging.info("백업 정리 시작")
    logging.info("테스트 모드: %s", dry_run)

    for name in COLLECTORS:

        folder = BACKUP_DIR / name

        if not folder.exists() or folder.is_symlink():
            continue

        backups = []

        for path in folder.iterdir():

            if path.is_symlink():
                continue

            if name in ("kamis", "asos"):
                if not path.is_file():
                    continue
                if path.suffix != ".csv":
                    continue

            else:
                if not path.is_dir():
                    continue

            timestamp = backup_time(path)

            if timestamp is not None:
                backups.append((path, timestamp))

        if not backups:

            logging.info("%s: 백업 없음", name)
            continue

        backups.sort(
            key=lambda x: x[1],
            reverse=True
        )

        keep = set()

        # 수집기별 최신 백업 유지
        keep.add(backups[0][0])

        monthly = {}

        for path, timestamp in backups:

            # 최근 7일 백업 유지
            if timestamp >= daily_cutoff:
                keep.add(path)

            month_index = (
                timestamp.year * 12
                + timestamp.month
            )

            # 최근 3개월의 월별 최신 백업 유지
            if month_index >= monthly_cutoff:

                if month_index not in monthly:
                    monthly[month_index] = path

        keep.update(monthly.values())

        logging.info(
            "%s: 전체 %d개, 보관 %d개",
            name,
            len(backups),
            len(keep)
        )

        for path, timestamp in backups:

            if path in keep:
                continue

            size = get_size(path)

            if dry_run:

                logging.info(
                    "삭제 예정: %s",
                    path.name
                )

            else:

                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()

                logging.info(
                    "삭제 완료: %s",
                    path.name
                )

            deleted_count += 1
            deleted_size += size

    logging.info(
        "%s 백업: %d개",
        "삭제 예정" if dry_run else "삭제 완료",
        deleted_count
    )

    logging.info(
        "%s 용량: %.2f MB",
        "확보 예정" if dry_run else "확보",
        deleted_size / 1024**2
    )

    logging.info("백업 정리 종료")


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--dry-run",
        action="store_true"
    )

    args = parser.parse_args()

    cleanup(args.dry_run)
