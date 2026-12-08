from log_config import setup_logging
import argparse
import logging
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import collect_asos as A


BASE = Path(__file__).resolve().parent

CSV_PATH = BASE / "raw" / "asos" / "asos_daily.csv"
BACKUP_DIR = BASE / "backups" / "asos"
LOG_DIR = BASE / "logs"

KEYS = ["date", "stn_id"]
KST = ZoneInfo("Asia/Seoul")

LOG_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

setup_logging("asos.log")


def update(lookback=7, dry_run=False):

    if not A.KEY:
        raise RuntimeError("공공데이터포털 인증키가 없습니다.")

    if not CSV_PATH.exists():
        raise FileNotFoundError(CSV_PATH)

    old = pd.read_csv(CSV_PATH, dtype=str)

    if list(old.columns) != A.OUT_F:
        raise RuntimeError("기존 CSV 컬럼이 일치하지 않습니다.")

    dates = pd.to_datetime(old["date"], errors="raise")

    if dates.empty or dates.isna().any():
        raise RuntimeError("기존 CSV 날짜 오류")

    if old[KEYS].isna().any().any():
        raise RuntimeError("기존 데이터 식별 키 누락")

    end = datetime.now(KST).date() - timedelta(days=1)

    stations = {
        stn_id: name
        for stn_id, name, note in A.DEFAULT_STATIONS
    }

    if set(old["stn_id"].unique()) != set(stations):
        raise RuntimeError("기존 관측소 목록이 일치하지 않습니다.")

    jobs = []

    # 관측소별 마지막 수집일 확인
    for stn_id, name in stations.items():

        last = dates[old["stn_id"] == stn_id].max()

        if pd.isna(last):
            raise RuntimeError(f"기존 데이터 없음: {name}")

        if last.date() > end:
            raise RuntimeError(f"미래 날짜 발견: {name}")

        start = last.date() - timedelta(days=lookback)

        # 최대 999일씩 분할
        current = start

        while current <= end:

            chunk_end = min(
                current + timedelta(days=998),
                end
            )

            jobs.append(
                (stn_id, name, current, chunk_end)
            )

            current = chunk_end + timedelta(days=1)

    logging.info("기존 데이터: %s행", f"{len(old):,}")
    logging.info("관측소: %d곳", len(stations))
    logging.info("마지막 날짜: %s", dates.max().date())
    logging.info("수집 종료일: %s", end)
    logging.info("예정 기본 API 요청: %d회", len(jobs))

    if dry_run:
        logging.info("테스트 모드: API 호출 및 CSV 수정 없음")
        return

    collected = []
    delayed_stations = []
    effective_end = end

    # 관측소별 기상 데이터 수집
    for i, (stn_id, name, start, finish) in enumerate(jobs, 1):

        items, total, err = A.fetch(
            stn_id,
            start,
            finish,
            rows=999
        )

        if err:
            raise RuntimeError(
                f"API 요청 실패: {stn_id} {name} "
                f"{start}~{finish}"
            )

        # 추가 페이지가 있는 경우 수집
        if total > len(items):

            pages = (total + 998) // 999

            for page in range(2, pages + 1):

                more, page_total, page_err = A.fetch(
                    stn_id,
                    start,
                    finish,
                    rows=999,
                    page=page
                )

                if page_err or page_total != total:
                    raise RuntimeError(
                        f"페이지 수집 실패: {name}, page={page}"
                    )

                items.extend(more)

                time.sleep(0.3)

        if len(items) != total:
            raise RuntimeError(f"수집 행 수 불일치: {name}")

        received_dates = set()

        for item in items:

            d = str(item.get("tm", ""))[:10]

            if not (start.isoformat() <= d <= finish.isoformat()):
                raise RuntimeError(
                    f"요청 범위 밖 날짜: {name} {d}"
                )

            if str(item.get("stnId", "")) != stn_id:
                raise RuntimeError(
                    f"관측소 번호 불일치: {name}"
                )

            if d in received_dates:
                raise RuntimeError(
                    f"API 응답 날짜 중복: {name} {d}"
                )

            received_dates.add(d)

            collected.append({
                "date": d,
                "stn_id": stn_id,
                "stn_name": item.get("stnNm", name),
                **{
                    field: item.get(field, "")
                    for field in A.FIELDS
                }
            })

        # 요청 기간 중 누락 날짜 확인
        expected_dates = {
            (start + timedelta(days=n)).isoformat()
            for n in range((finish - start).days + 1)
        }

        missing = expected_dates - received_dates

        if missing:

            # 어제 데이터만 누락된 경우 공개 지연 허용
            if missing == {end.isoformat()} and finish == end:

                delayed_stations.append(name)

                logging.warning(
                    "최신 날짜 공개 대기: %s %s",
                    name,
                    end
                )

            else:
                raise RuntimeError(
                    f"관측 데이터 누락: {name} "
                    f"{sorted(missing)}"
                )

        logging.info(
            "[%d/%d] %s %s %s~%s: %d행",
            i,
            len(jobs),
            stn_id,
            name,
            start,
            finish,
            len(items)
        )

        time.sleep(0.3)

    # 일부 관측소라도 최신 날짜가 누락되면
    # 모든 관측소에 동일한 수집 종료일 적용
    if delayed_stations:

        effective_end = end - timedelta(days=1)

        logging.warning(
            "최신 날짜 미확보 관측소: %d/%d",
            len(delayed_stations),
            len(stations)
        )

        logging.warning(
            "수집 종료일 조정: %s -> %s",
            end,
            effective_end
        )

        collected = [
            row for row in collected
            if row["date"] <= effective_end.isoformat()
        ]

    # 기존 데이터와 신규 데이터를 합쳐
    # 갱신 종료일의 관측소 완전성 확인
    final_stations = set(
        old.loc[
            old["date"] == effective_end.isoformat(),
            "stn_id"
        ]
    )

    final_stations.update(
        row["stn_id"]
        for row in collected
        if row["date"] == effective_end.isoformat()
    )

    if final_stations != set(stations):
        raise RuntimeError(
            "최종 수집 날짜의 관측소 데이터 불완전"
        )

    logging.info(
        "최종 수집 가능 날짜: %s (%d/%d 관측소)",
        effective_end,
        len(final_stations),
        len(stations)
    )

    if not collected:
        logging.warning("신규 수집 데이터 없음")
        return

    new = pd.DataFrame(
        collected,
        columns=A.OUT_F
    ).astype("string")

    new_dates = pd.to_datetime(
        new["date"],
        errors="raise"
    )

    if new_dates.isna().any():
        raise RuntimeError("신규 데이터 날짜 오류")

    if new[KEYS].isna().any().any():
        raise RuntimeError("신규 데이터 식별 키 누락")

    # 기존 데이터와 신규 데이터 병합
    merged = pd.concat(
        [old, new],
        ignore_index=True
    )

    before = len(merged)

    merged = merged.drop_duplicates(
        subset=KEYS,
        keep="last"
    )

    merged = merged.sort_values(
        ["stn_id", "date"]
    ).reset_index(drop=True)

    removed = before - len(merged)

    # 기존 식별 키가 유지되는지 검증
    old_keys = pd.MultiIndex.from_frame(old[KEYS])
    merged_keys = pd.MultiIndex.from_frame(merged[KEYS])

    if not old_keys.isin(merged_keys).all():
        raise RuntimeError("기존 데이터 손실 가능성 발견")

    # 기존 CSV 백업
    timestamp = datetime.now(KST).strftime(
        "%Y%m%d_%H%M%S_%f"
    )

    backup = BACKUP_DIR / f"asos_daily_{timestamp}.csv"

    shutil.copy2(CSV_PATH, backup)

    # 임시 파일 저장 후 기존 CSV 교체
    temp = CSV_PATH.with_suffix(".tmp")

    merged.to_csv(
        temp,
        index=False,
        encoding="utf-8-sig"
    )

    temp.replace(CSV_PATH)

    logging.info("신규 수집: %s행", f"{len(new):,}")
    logging.info("중복 제거: %s행", f"{removed:,}")
    logging.info("실제 증가: %s행", f"{len(merged) - len(old):,}")
    logging.info("최종 데이터: %s행", f"{len(merged):,}")
    logging.info("마지막 날짜: %s", merged["date"].max())
    logging.info("백업 파일: %s", backup)
    logging.info("실제 API 호출: %d회", A.CALLS)
    logging.info("ASOS 갱신 완료")


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--lookback",
        type=int,
        default=7
    )

    parser.add_argument(
        "--dry-run",
        action="store_true"
    )

    args = parser.parse_args()

    if args.lookback < 0:
        parser.error("--lookback은 0 이상이어야 합니다.")

    try:
        update(args.lookback, args.dry_run)

    except Exception as exc:
        logging.error("ASOS 갱신 실패: %s", type(exc).__name__)

        if isinstance(exc, RuntimeError):
            logging.error("%s", exc)

        raise SystemExit(1)
