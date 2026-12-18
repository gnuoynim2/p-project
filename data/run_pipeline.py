
import argparse
import fcntl
import logging
import subprocess
import sys
import time

from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from logging.handlers import TimedRotatingFileHandler


BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
STATE_DIR = BASE_DIR / "state"

LOCK_PATH = STATE_DIR / "pipeline.lock"

STAGES = [
    ("데이터 수집", "run_all.py"),
    ("데이터 전처리", "run_preprocessing.py"),
    ("DB 통합 적재", "load_all.py"),
    ("백업 정리", "cleanup_backups.py"),
    ("AI 매일 예측", "predict_today.py"),
    ("AI 예측 적재", "load_live_predictions.py"),
    ("AI 실제 가격 채우기", "fill_actual_prices.py")
]


def setup_logger():

    LOG_DIR.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("pipeline")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(message)s"
    )

    file_handler = TimedRotatingFileHandler(
        LOG_DIR / "pipeline.log",
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8"
    )

    console_handler = logging.StreamHandler()

    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    return logger


def check_environment(logger):

    required = [
        BASE_DIR / ".env",
        BASE_DIR / "db_config.py",
        BASE_DIR / "preprocess.py",
        BASE_DIR / "build_dataset.py",
        BASE_DIR / "train_model.py",
        BASE_DIR.parent / "backend/V3__init_schema.sql",
        BASE_DIR.parent / "backend/weather_station_seed.sql",
        BASE_DIR / "raw/kamis/kamis_bydate.csv",
        BASE_DIR / "raw/asos/asos_daily.csv",
        BASE_DIR / "raw/katsale/katsale_items.csv",
        BASE_DIR / "raw/katsale/katsale_origin.csv"
    ]

    required.extend(
        BASE_DIR / filename
        for _, filename in STAGES
    )

    for path in required:

        if not path.is_file():
            raise FileNotFoundError(path)

    # DB 연결 사전 확인
    from db_config import get_connection

    with get_connection() as conn:


        with conn.cursor() as cur:

            cur.execute("SELECT current_database()")

            db = cur.fetchone()[0]

            if db != "gallae_v3":
                raise RuntimeError(
                    f"잘못된 연결 DB: {db}"
                )

            logger.info("연결 DB: %s", db)

            cur.execute("SELECT 1")

            if cur.fetchone()[0] != 1:
                raise RuntimeError("DB 연결 확인 실패")

            tables = [
                "series",
                "price_daily",
                "series_market_map",
                "weather_station",
                "weather_station_daily",
                "weather_daily",
                "katsale_daily",
                "katsale_origin_daily",
                "trade_item_daily",
                "trade_origin_daily",
                "prediction",
                "model_score",
                "model_score_summary",
                "forecast_factor",
                "watchlist",
                "menu",
                "menu_ingredient"
            ]

            for table in tables:

                cur.execute(
                    "SELECT to_regclass(%s)",
                    ("public." + table,)
                )

                if cur.fetchone()[0] is None:
                    raise RuntimeError(
                        f"DB 테이블 없음: {table}"
                    )

    subprocess.run(
        [
            sys.executable,
            "-u",
            str(BASE_DIR / "load_all.py"),
            "--check"
        ],
        cwd=BASE_DIR,
        check=True
    )

    logger.info("필수 파일 및 DB 연결 확인 완료")


def run_pipeline(logger, skip_collect=False):

    total_start = time.monotonic()
    results = []

    stages = STAGES.copy()

    if skip_collect:

        stages = stages[1:]

        logger.warning(
            "수집 생략: 현재 원본 데이터 사용"
        )

    check_environment(logger)

    for index, (name, filename) in enumerate(
        stages, start=1
    ):

        logger.info("=" * 60)

        logger.info(
            "[%d/%d] %s 시작",
            index,
            len(stages),
            name
        )

        logger.info("실행 파일: %s", filename)

        start = time.monotonic()

        command = [
            sys.executable,
            "-u",
            str(BASE_DIR / filename)
        ]

        if filename == "run_all.py":
            command.append("--skip-cleanup")

        with subprocess.Popen(
            command,
            cwd=BASE_DIR,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1
        ) as process:

            for line in process.stdout:

                logger.info(
                    "[%s] %s",
                    filename,
                    line.rstrip()
                )

            returncode = process.wait()

        elapsed = time.monotonic() - start

        success = returncode == 0

        results.append(
            (name, success, elapsed)
        )

        if not success:

            logger.error(
                "%s 실패: exit code=%d",
                filename,
                returncode
            )

            logger.error("후속 작업 실행 중단")

            break

        logger.info(
            "%s 성공: %.2f초",
            name,
            elapsed
        )

    logger.info("=" * 60)
    logger.info("전체 파이프라인 실행 결과")

    for name, success, elapsed in results:

        logger.info(
            "%s | %s | %.2f초",
            name,
            "SUCCESS" if success else "FAIL",
            elapsed
        )

    success_count = sum(
        success for _, success, _ in results
    )

    logger.info(
        "성공: %d/%d",
        success_count,
        len(stages)
    )

    logger.info(
        "전체 소요 시간: %.2f초",
        time.monotonic() - total_start
    )

    if success_count != len(stages):

        logger.error("전체 파이프라인 실패")
        return 1

    logger.info("전체 파이프라인 성공")

    return 0


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--skip-collect",
        action="store_true",
        help="API 수집을 생략하고 기존 원본으로 실행"
    )

    parser.add_argument(
        "--check",
        action="store_true",
        help="필수 파일 및 DB 연결만 검사"
    )

    args = parser.parse_args()

    STATE_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    logger = setup_logger()

    with LOCK_PATH.open("a") as lock:

        try:

            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError:

            logger.error(
                "전체 파이프라인이 이미 실행 중입니다."
            )

            return 1

        try:

            logger.info("=" * 60)
            logger.info("농산물 데이터 자동화 파이프라인")

            logger.info(
                "실행 시각: %s",
                datetime.now(
                    ZoneInfo("Asia/Seoul")
                ).isoformat()
            )

            logger.info(
                "Python: %s",
                sys.executable
            )

            if args.check:

                check_environment(logger)

                logger.info("환경 검사 성공")

                return 0

            return run_pipeline(
                logger,
                skip_collect=args.skip_collect
            )

        except Exception:

            logger.exception(
                "파이프라인 실행 중 오류 발생"
            )

            return 1

        finally:

            fcntl.flock(
                lock,
                fcntl.LOCK_UN
            )


if __name__ == "__main__":
    sys.exit(main())
