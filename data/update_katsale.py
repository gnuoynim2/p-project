from log_config import setup_logging
import argparse
import logging
import math
import shutil
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import collect_katsale as K


BASE = Path(__file__).resolve().parent

RAW_DIR = BASE / "raw" / "katsale"

ITEM_PATH = RAW_DIR / "katsale_items.csv"
ORIGIN_PATH = RAW_DIR / "katsale_origin.csv"

BACKUP_DIR = BASE / "backups" / "katsale"
LOG_DIR = BASE / "logs"

ITEM_KEYS = [
    "date", "market", "lcls_cd",
    "mcls_cd", "scls_cd", "unit"
]

ORIGIN_KEYS = [
    "date", "market", "lcls",
    "mcls_cd", "origin_sido", "unit"
]

KST = ZoneInfo("Asia/Seoul")

LOG_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

setup_logging("katsale.log")


# 날짜별 전체 페이지 수집
def fetch_all(day, market, page_size):

    rows, total = K.fetch(
        day, market, page_size, 1
    )

    if total < 0 or len(rows) > total:
        raise RuntimeError("API 응답 행 수 오류")

    if total > 0 and not rows:
        raise RuntimeError("API 첫 페이지 데이터 누락")

    if len(rows) < total:

        actual_size = len(rows)
        pages = math.ceil(total / actual_size)

        for page in range(2, pages + 1):

            more, page_total = K.fetch(
                day, market, page_size, page
            )

            if page_total != total or not more:
                raise RuntimeError(
                    f"페이지 수집 오류: {day}, page={page}"
                )

            rows.extend(more)

            time.sleep(0.3)

    if len(rows) != total:
        raise RuntimeError(
            f"전체 행 수 불일치: {len(rows)}/{total}"
        )

    for row in rows:

        if str(row.get("trd_clcln_ymd")) != day:
            raise RuntimeError("API 응답 날짜 불일치")

        if str(row.get("whsl_mrkt_cd")) != market:
            raise RuntimeError("API 응답 시장 불일치")

    return rows


# 거래량 및 금액 검증
def number(value):

    result = float(str(value).replace(",", ""))

    if not math.isfinite(result):
        raise RuntimeError("거래량 또는 거래금액 오류")

    return result


# 기존 수집 코드와 동일한 방식으로 집계
def aggregate(rows, day, market):

    items = defaultdict(lambda: [0.0, 0.0, 0])
    origins = defaultdict(lambda: [0.0, 0.0])

    for row in rows:

        qty = number(row.get("unit_tot_qty"))
        amount = number(row.get("totprc"))

        unit = row.get("unit_nm", "")

        item_key = (
            row.get("gds_lclsf_cd"),
            row.get("gds_lclsf_nm"),
            row.get("gds_mclsf_cd"),
            row.get("gds_mclsf_nm"),
            row.get("gds_sclsf_cd"),
            row.get("gds_sclsf_nm"),
            unit
        )

        items[item_key][0] += qty
        items[item_key][1] += amount
        items[item_key][2] += 1

        sido = (
            str(row.get("plor_nm") or "")
            .split(" ")[0] or "미상"
        )

        origin_key = (
            row.get("gds_lclsf_nm"),
            row.get("gds_mclsf_cd"),
            row.get("gds_mclsf_nm"),
            sido,
            unit
        )

        origins[origin_key][0] += qty
        origins[origin_key][1] += amount

    item_rows = []
    origin_rows = []

    for key, values in items.items():

        lc, ln, mc, mn, sc, sn, unit = key
        qty, amount, count = values

        item_rows.append({
            "date": day,
            "market": market,
            "lcls_cd": lc,
            "lcls": ln,
            "mcls_cd": mc,
            "mcls": mn,
            "scls_cd": sc,
            "scls": sn,
            "unit": unit,
            "qty": round(qty, 1),
            "amount": round(amount),
            "price_per_unit": (
                round(amount / qty, 1) if qty else ""
            ),
            "n_rows": count
        })

    for key, values in origins.items():

        ln, mc, mn, sido, unit = key
        qty, amount = values

        origin_rows.append({
            "date": day,
            "market": market,
            "lcls": ln,
            "mcls_cd": mc,
            "mcls": mn,
            "origin_sido": sido,
            "unit": unit,
            "qty": round(qty, 1),
            "amount": round(amount)
        })

    if sum(r["n_rows"] for r in item_rows) != len(rows):
        raise RuntimeError("원본 거래 건수와 집계 건수 불일치")

    return item_rows, origin_rows


# 품목별 데이터와 산지별 데이터 비교
def validate_totals(items, origins):

    group_keys = ["date", "market", "unit"]

    def totals(df):

        temp = df.copy()

        temp["qty"] = pd.to_numeric(
            temp["qty"], errors="raise"
        )

        temp["amount"] = pd.to_numeric(
            temp["amount"], errors="raise"
        )

        return temp.groupby(group_keys).agg(
            qty=("qty", "sum"),
            amount=("amount", "sum"),
            count=("qty", "size")
        )

    a = totals(items)
    b = totals(origins)

    if set(a.index) != set(b.index):
        raise RuntimeError("두 파일의 집계 대상 불일치")

    b = b.reindex(a.index)

    qty_diff = (a["qty"] - b["qty"]).abs()
    amount_diff = (a["amount"] - b["amount"]).abs()

    # 각 집계 행의 반올림 오차 허용
    qty_limit = (a["count"] + b["count"]) * 0.05
    amount_limit = (a["count"] + b["count"]) * 0.5

    if (qty_diff > qty_limit + 0.0001).any():
        raise RuntimeError("거래량 집계 불일치")

    if (amount_diff > amount_limit + 0.0001).any():
        raise RuntimeError("거래금액 집계 불일치")


# 재수집에 성공한 날짜와 시장만 교체
def replace_days(old, new, keys, replaced):

    old_pairs = pd.MultiIndex.from_frame(
        old[["date", "market"]]
    )

    keep = ~old_pairs.isin(replaced)

    merged = pd.concat(
        [old.loc[keep], new],
        ignore_index=True
    )

    if merged.duplicated(subset=keys).any():
        raise RuntimeError("병합 후 식별 키 중복 발견")

    return merged.sort_values(
        keys
    ).reset_index(drop=True)


# 두 CSV 파일 백업 및 저장
def save_files(items, origins):

    timestamp = datetime.now(KST).strftime(
        "%Y%m%d_%H%M%S_%f"
    )

    backup = BACKUP_DIR / timestamp
    backup.mkdir(parents=True, exist_ok=False)

    item_backup = backup / ITEM_PATH.name
    origin_backup = backup / ORIGIN_PATH.name

    shutil.copy2(ITEM_PATH, item_backup)
    shutil.copy2(ORIGIN_PATH, origin_backup)

    item_temp = ITEM_PATH.with_suffix(".tmp")
    origin_temp = ORIGIN_PATH.with_suffix(".tmp")

    try:

        items.to_csv(
            item_temp,
            index=False,
            encoding="utf-8-sig"
        )

        origins.to_csv(
            origin_temp,
            index=False,
            encoding="utf-8-sig"
        )

        item_temp.replace(ITEM_PATH)
        origin_temp.replace(ORIGIN_PATH)

    except Exception:

        shutil.copy2(item_backup, ITEM_PATH)
        shutil.copy2(origin_backup, ORIGIN_PATH)

        logging.error("저장 실패: 기존 CSV 복구 완료")

        raise

    finally:

        item_temp.unlink(missing_ok=True)
        origin_temp.unlink(missing_ok=True)

    logging.info("백업 폴더: %s", backup)


def update(lookback=7, page_size=10000, dry_run=False):

    if not K.KEY:
        raise RuntimeError("공공데이터포털 인증키가 없습니다.")

    old_items = pd.read_csv(
        ITEM_PATH, dtype=str, keep_default_na=False
    )

    old_origins = pd.read_csv(
        ORIGIN_PATH, dtype=str, keep_default_na=False
    )

    if list(old_items.columns) != K.ITEM_F:
        raise RuntimeError("ITEMS 컬럼 불일치")

    if list(old_origins.columns) != K.ORIG_F:
        raise RuntimeError("ORIGIN 컬럼 불일치")

    if old_items.duplicated(subset=ITEM_KEYS).any():
        raise RuntimeError("기존 ITEMS 식별 키 중복")

    if old_origins.duplicated(subset=ORIGIN_KEYS).any():
        raise RuntimeError("기존 ORIGIN 식별 키 중복")

    item_markets = set(old_items["market"])
    origin_markets = set(old_origins["market"])

    if item_markets != origin_markets:
        raise RuntimeError("두 CSV의 시장 목록 불일치")

    end = datetime.now(KST).date() - timedelta(days=1)

    jobs = []

    for market in sorted(item_markets):

        last_item = pd.to_datetime(
            old_items.loc[
                old_items["market"] == market, "date"
            ]
        ).max().date()

        last_origin = pd.to_datetime(
            old_origins.loc[
                old_origins["market"] == market, "date"
            ]
        ).max().date()

        if max(last_item, last_origin) > end:
            raise RuntimeError("기존 데이터 미래 날짜 발견")

        start = min(
            last_item, last_origin
        ) - timedelta(days=lookback)

        current = start

        while current <= end:

            jobs.append(
                (current.isoformat(), market)
            )

            current += timedelta(days=1)

    logging.info("기존 ITEMS: %s행", f"{len(old_items):,}")
    logging.info("기존 ORIGIN: %s행", f"{len(old_origins):,}")
    logging.info("시장: %s", sorted(item_markets))
    logging.info("수집 종료일: %s", end)
    logging.info("예정 기본 API 요청: %d회", len(jobs))

    if dry_run:

        logging.info("수집 시작일: %s", jobs[0][0])
        logging.info("테스트 모드: API 호출 및 CSV 수정 없음")

        return

    collected_items = []
    collected_origins = []

    replaced = set()

    existing_pairs = set(
        old_items[["date", "market"]]
        .drop_duplicates()
        .itertuples(index=False, name=None)
    )

    existing_pairs.update(
        old_origins[["date", "market"]]
        .drop_duplicates()
        .itertuples(index=False, name=None)
    )

    raw_count = 0

    for i, (day, market) in enumerate(jobs, 1):

        rows = fetch_all(day, market, page_size)

        if not rows:

            if (day, market) in existing_pairs:
                raise RuntimeError(
                    f"기존 거래 날짜에 0행 응답: {day}"
                )

            logging.info(
                "[%d/%d] %s %s: 거래 데이터 없음",
                i, len(jobs), day, market
            )

            time.sleep(0.3)
            continue

        items, origins = aggregate(
            rows, day, market
        )

        collected_items.extend(items)
        collected_origins.extend(origins)

        replaced.add((day, market))

        raw_count += len(rows)

        logging.info(
            "[%d/%d] %s %s: 원본 %d행, "
            "ITEMS %d행, ORIGIN %d행",
            i, len(jobs), day, market,
            len(rows), len(items), len(origins)
        )

        time.sleep(0.3)

    if not replaced:
        logging.warning("갱신할 거래 데이터 없음")
        return

    new_items = pd.DataFrame(
        collected_items,
        columns=K.ITEM_F
    ).fillna("").astype(str)

    new_origins = pd.DataFrame(
        collected_origins,
        columns=K.ORIG_F
    ).fillna("").astype(str)

    if new_items.duplicated(subset=ITEM_KEYS).any():
        raise RuntimeError("신규 ITEMS 식별 키 중복")

    if new_origins.duplicated(subset=ORIGIN_KEYS).any():
        raise RuntimeError("신규 ORIGIN 식별 키 중복")

    # 기존 ORIGIN의 빈 대분류명은 허용
    for df, keys in [
        (new_items, ITEM_KEYS),
        (new_origins, ORIGIN_KEYS)
    ]:

        required = [k for k in keys if k != "lcls"]

        if df[required].eq("").any().any():
            raise RuntimeError("신규 데이터 식별 키 누락")

    validate_totals(new_items, new_origins)

    merged_items = replace_days(
        old_items, new_items,
        ITEM_KEYS, replaced
    )

    merged_origins = replace_days(
        old_origins, new_origins,
        ORIGIN_KEYS, replaced
    )

    save_files(merged_items, merged_origins)

    logging.info("수집 원본: %s행", f"{raw_count:,}")
    logging.info("갱신 날짜·시장: %d개", len(replaced))

    logging.info(
        "ITEMS 실제 증가: %s행",
        f"{len(merged_items) - len(old_items):,}"
    )

    logging.info(
        "ORIGIN 실제 증가: %s행",
        f"{len(merged_origins) - len(old_origins):,}"
    )

    logging.info(
        "최종 ITEMS: %s행",
        f"{len(merged_items):,}"
    )

    logging.info(
        "최종 ORIGIN: %s행",
        f"{len(merged_origins):,}"
    )

    logging.info(
        "ITEMS 마지막 날짜: %s",
        merged_items["date"].max()
    )

    logging.info(
        "ORIGIN 마지막 날짜: %s",
        merged_origins["date"].max()
    )

    logging.info("실제 API 호출: %d회", K.CALLS)
    logging.info("KATSALE 갱신 완료")


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--lookback",
        type=int,
        default=7
    )

    parser.add_argument(
        "--rows",
        type=int,
        default=10000
    )

    parser.add_argument(
        "--dry-run",
        action="store_true"
    )

    args = parser.parse_args()

    if args.lookback < 0:
        parser.error("--lookback은 0 이상이어야 합니다.")

    if not 1 <= args.rows <= 10000:
        parser.error("--rows는 1~10000이어야 합니다.")

    try:

        update(
            args.lookback,
            args.rows,
            args.dry_run
        )

    except Exception as exc:

        logging.error(
            "KATSALE 갱신 실패: %s",
            type(exc).__name__
        )

        raise SystemExit(1)
