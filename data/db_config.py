import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")

ALLOWED_DB_NAME = "gallae_v3"
LOCAL_HOST = "127.0.0.1"


def get_db_settings():

    env = os.getenv("DB_ENV", "local").strip()
    host = os.environ["DB_HOST"].strip()
    port = int(os.environ["DB_PORT"])
    dbname = os.environ["DB_NAME"].strip()

    if env not in {"local", "aws"}:
        raise RuntimeError(f"허용되지 않은 DB_ENV: {env}")

    if dbname != ALLOWED_DB_NAME:
        raise RuntimeError(
            f"허용되지 않은 데이터베이스: {dbname}"
        )

    if port != 5432:
        raise RuntimeError("허용되지 않은 DB 포트")

    settings = {
        "host": host,
        "port": port,
        "dbname": dbname,
        "user": os.environ["DB_USER"],
        "password": os.environ["DB_PASSWORD"],
        "connect_timeout": 10,
    }

    if env == "local":

        if host != LOCAL_HOST:
            raise RuntimeError(
                "local 환경에서는 127.0.0.1만 허용됩니다"
            )

        settings["sslmode"] = "disable"

    else:

        allowed_host = os.environ["DB_ALLOWED_HOST"].strip()

        if not allowed_host.endswith(
            ".rds.amazonaws.com"
        ):
            raise RuntimeError("올바른 RDS 주소가 아닙니다")

        if host != allowed_host:
            raise RuntimeError(
                "허용되지 않은 RDS 호스트"
            )

        cert = Path(
            os.environ["PGSSLROOTCERT"]
        ).expanduser()

        if not cert.is_file():
            raise RuntimeError(
                "RDS CA 인증서 파일이 없습니다"
            )

        settings["sslmode"] = "verify-full"
        settings["sslrootcert"] = str(cert.resolve())

    return settings


def get_connection():

    settings = get_db_settings()

    conn = psycopg.connect(**settings)

    try:

        if conn.info.dbname != ALLOWED_DB_NAME:
            raise RuntimeError(
                "연결된 데이터베이스 이름 불일치"
            )

        if conn.info.host != settings["host"]:
            raise RuntimeError(
                "연결된 데이터베이스 호스트 불일치"
            )

    except Exception:
        conn.close()
        raise

    return conn
