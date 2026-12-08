
import logging

from logging.handlers import TimedRotatingFileHandler
from pathlib import Path


BASE = Path(__file__).resolve().parent
LOG_DIR = BASE / "logs"

LOG_DIR.mkdir(parents=True, exist_ok=True)


def setup_logging(filename):

    file_handler = TimedRotatingFileHandler(
        filename=LOG_DIR / filename,
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8"
    )

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            file_handler,
            logging.StreamHandler()
        ]
    )
