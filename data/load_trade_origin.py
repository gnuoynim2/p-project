from agriculture_config import AGRICULTURE_LCLS
from sync_guard import check_missing_rows
import time
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP

import pandas as pd
from db_config import get_connection


BASE_DIR = Path(__file__).resolve().parent

ORIGIN_PATH = (
    BASE_DIR / "raw" / "katsale" / "katsale_origin.csv"
)

CATEGORIES = [
    "식량작물",
    "채소류",
    "특용작물",
    "과일류"
]

DB_COLUMNS = [
    "lcls",
    "market_mcls",
    "trade_date",
    "origin_sido",
    "volume_kg",
    "amount_won"
]


# 국내 산지 약칭 및 기존 명칭 정규화
SIDO_MAP = {
    "서울": "서울특별시",
    "부산": "부산광역시",
    "대구": "대구광역시",
    "인천": "인천광역시",
    "광주": "광주광역시",
    "대전": "대전광역시",
    "울산": "울산광역시",
    "세종": "세종특별자치시",

    "경기": "경기도",
    "강원": "강원특별자치도",
    "강원도": "강원특별자치도",

    "충북": "충청북도",
    "충남": "충청남도",

    "전북": "전북특별자치도",
    "전라북도": "전북특별자치도",
    "전남": "전라남도",

    "경북": "경상북도",
    "경남": "경상남도",

    "제주": "제주특별자치도",
    "제주도": "제주특별자치도"
}


def normalize_origin(value):

    value = value.strip()

    if not value:
        raise ValueError("빈 산지명 발견")

    # 해외 국가 및 불명확한 산지명은 원본 유지
    return SIDO_MAP.get(value, value)


def get_targets(cur):

    cur.execute("""
        SELECT DISTINCT m.market_mcls
        FROM series_market_map m
        JOIN series s
            ON m.series_id = s.series_id
        WHERE s.market = '도매'
          AND s."group" = '농산'
          AND m.market_mcls IS NOT NULL
        ORDER BY m.market_mcls
    """)

    targets = {
        row[0] for row in cur.fetchall()
    }

    if not targets:
        raise ValueError("유효한 중분류 매핑이 없습니다.")

    print(
        f"[ORIGIN] 활용 대상 중분류: "
        f"{len(targets)}개"
    )

    return targets


def prepare_data(targets):

    df = pd.read_csv(
        ORIGIN_PATH,
        dtype=str,
        keep_default_na=False
    )

    print(
        f"[ORIGIN] 전체 원본: "
        f"{len(df):,}행"
    )

    required = [
        "date",
        "market",
        "lcls",
        "mcls_cd",
        "mcls",
        "origin_sido",
        "unit",
        "qty",
        "amount"
    ]

    missing = set(required) - set(df.columns)

    if missing:
        raise ValueError(
            f"필수 컬럼 누락: {missing}"
        )

    df = df[
        df["lcls"].isin(AGRICULTURE_LCLS)
        & df["mcls"].isin(targets)
    ].copy()

    if df.empty:
        raise ValueError("적재 대상 데이터가 없습니다.")

    print(
        f"[ORIGIN] 적재 후보: "
        f"{len(df):,}행"
    )

    # 모든 대상 중분류가 존재하는지 검증
    unmatched = targets - set(df["mcls"])

    if unmatched:
        raise ValueError(
            f"중분류 연결 실패: {unmatched}"
        )

    # 필수 값 검증
    for col in required:

        if df[col].str.strip().eq("").any():
            raise ValueError(
                f"필수 값 누락: {col}"
            )

    # 가락시장 단일 시장 확인
    if set(df["market"]) != {"110001"}:
        raise ValueError(
            "예상하지 않은 시장 코드 발견"
        )

    # 거래량 단위 확인
    if set(df["unit"]) != {"kg"}:
        raise ValueError(
            "kg 이외의 거래 단위 발견"
        )

    # 대분류별 중분류 구성 확인
    classes = df[
        ["lcls", "mcls_cd", "mcls"]
    ].drop_duplicates()

    cross_classes = (
        classes.groupby("mcls")["lcls"]
        .nunique()
    )

    multiple_codes = (
        classes.groupby(["lcls", "mcls"])["mcls_cd"]
        .nunique()
    )

    print(
        "[ORIGIN] 대분류가 다른 동명 품목: "
        f"{cross_classes.gt(1).sum()}개"
    )

    print(
        "[ORIGIN] 동일 분류 내 복수 코드 품목: "
        f"{multiple_codes.gt(1).sum()}개"
    )

    # 대분류가 다르면 별도 집계
    # 동일 대분류와 중분류명은 코드가 달라도 합산

    # 원본 복합키 중복 검증
    keys = [
        "date",
        "market",
        "lcls",
        "mcls_cd",
        "mcls",
        "origin_sido",
        "unit"
    ]

    if df.duplicated(keys).any():
        raise ValueError(
            "원본 복합키 중복 발견"
        )

    df["date"] = pd.to_datetime(
        df["date"],
        format="%Y-%m-%d",
        errors="raise"
    ).dt.date

    # 정확한 소수점 계산
    df["qty"] = df["qty"].map(Decimal)
    df["amount"] = df["amount"].map(Decimal)

    for col in ["qty", "amount"]:

        if not df[col].map(
            lambda v: v.is_finite()
        ).all():
            raise ValueError(
                f"비정상 숫자 발견: {col}"
            )

    if not df["amount"].map(
        lambda v: v == v.to_integral_value()
    ).all():
        raise ValueError(
            "거래금액 소수점 발견"
        )

    print(
        f"[ORIGIN] 원본 음수 거래량: "
        f"{(df['qty'] < 0).sum():,}행"
    )

    print(
        f"[ORIGIN] 원본 음수 거래금액: "
        f"{(df['amount'] < 0).sum():,}행"
    )

    # 정규화 전 합계 저장
    qty_before = df["qty"].sum()
    amount_before = df["amount"].sum()

    origin_before = df["origin_sido"].nunique()

    df["origin_sido"] = df[
        "origin_sido"
    ].map(normalize_origin)

    origin_after = df["origin_sido"].nunique()

    print(
        f"[ORIGIN] 산지 고유값: "
        f"{origin_before}개 -> {origin_after}개"
    )

    # 산지명 정규화 이후 동일 키 합산
    result = (
        df.groupby(
            ["lcls", "mcls", "date", "origin_sido"],
            as_index=False
        )[["qty", "amount"]]
        .sum()
    )

    # 합산 과정에서 데이터 손실이 없는지 확인
    if result["qty"].sum() != qty_before:
        raise ValueError(
            "정규화 후 거래량 합계 불일치"
        )

    if result["amount"].sum() != amount_before:
        raise ValueError(
            "정규화 후 거래금액 합계 불일치"
        )

    print(
        "[ORIGIN] 정규화 전후 합계 일치"
    )

    result = result.rename(columns={
        "mcls": "market_mcls",
        "date": "trade_date",
        "qty": "volume_kg",
        "amount": "amount_won"
    })

    # PostgreSQL 문자열 길이 검증
    if result["lcls"].str.len().gt(30).any():
        raise ValueError(
            "대분류명 길이 초과"
        )

    if result["market_mcls"].str.len().gt(50).any():
        raise ValueError(
            "중분류명 길이 초과"
        )

    if result["origin_sido"].str.len().gt(20).any():
        raise ValueError(
            "산지명 길이 초과"
        )

    # PostgreSQL NUMERIC(14,2)
    def convert_volume(value):

        value = value.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        if abs(value) > Decimal("999999999999.99"):
            raise ValueError(
                "거래량 자료형 범위 초과"
            )

        return value

    # PostgreSQL BIGINT
    def convert_amount(value):

        value = int(value)

        if not -(2 ** 63) <= value <= 2 ** 63 - 1:
            raise ValueError(
                "거래금액 자료형 범위 초과"
            )

        return value

    result["volume_kg"] = result[
        "volume_kg"
    ].map(convert_volume)

    result["amount_won"] = result[
        "amount_won"
    ].map(convert_amount)

    # DB 자료형 변환에 따른 합계 차이 검증
    qty_after = result["volume_kg"].sum()
    amount_after = sum(
        int(v) for v in result["amount_won"]
    )

    print(
        f"[ORIGIN] 원본 거래량 합계: "
        f"{qty_before:,}kg"
    )

    print(
        f"[ORIGIN] 적재 거래량 합계: "
        f"{qty_after:,}kg"
    )

    print(
        f"[ORIGIN] 거래량 반올림 차이: "
        f"{qty_after - qty_before}kg"
    )

    if Decimal(amount_after) != amount_before:
        raise ValueError(
            "자료형 변환 후 거래금액 불일치"
        )

    print(
        f"[ORIGIN] 거래금액 합계: "
        f"{amount_after:,}원"
    )

    # 최종 DB 기본키 검증
    if result.duplicated([
        "lcls",
        "market_mcls",
        "trade_date",
        "origin_sido"
    ]).any():
        raise ValueError(
            "DB 기본키 중복 발견"
        )

    result = result[DB_COLUMNS].sort_values([
        "lcls",
        "market_mcls",
        "trade_date",
        "origin_sido"
    ])

    print(
        f"[ORIGIN] 최종 적재 대상: "
        f"{len(result):,}행"
    )

    print(
        f"[ORIGIN] 중분류 수: "
        f"{result['market_mcls'].nunique()}개"
    )

    print(
        f"[ORIGIN] 날짜 범위: "
        f"{result['trade_date'].min()} ~ "
        f"{result['trade_date'].max()}"
    )

    return result


def load_data(cur, result):

    cur.execute("""
        CREATE TEMP TABLE staging_trade_origin (
            lcls VARCHAR(30) NOT NULL,
            market_mcls VARCHAR(50) NOT NULL,
            trade_date DATE NOT NULL,
            origin_sido VARCHAR(20) NOT NULL,
            volume_kg NUMERIC(14,2) NOT NULL,
            amount_won BIGINT NOT NULL,

            PRIMARY KEY (
                lcls,
                market_mcls,
                trade_date,
                origin_sido
            )
        )
        ON COMMIT DROP
    """)

    with cur.copy("""
        COPY staging_trade_origin (
            lcls,
            market_mcls,
            trade_date,
            origin_sido,
            volume_kg,
            amount_won
        )
        FROM STDIN
    """) as copy:

        for row in result.itertuples(
            index=False,
            name=None
        ):
            copy.write_row(row)

    print(
        "[ORIGIN] 임시 테이블 COPY 완료"
    )
    cur.execute("ANALYZE staging_trade_origin")

    check_missing_rows(cur, "trade_origin_daily")

    print("[ORIGIN] UPSERT 시작")
    cur.execute("""
        INSERT INTO trade_origin_daily (
            lcls,
            market_mcls,
            trade_date,
            origin_sido,
            volume_kg,
            amount_won
        )
        SELECT
            lcls,
            market_mcls,
            trade_date,
            origin_sido,
            volume_kg,
            amount_won
        FROM staging_trade_origin

        ON CONFLICT (
            lcls,
            market_mcls,
            trade_date,
            origin_sido
        )
        DO UPDATE SET
            volume_kg = EXCLUDED.volume_kg,
            amount_won = EXCLUDED.amount_won

        WHERE (
            trade_origin_daily.volume_kg,
            trade_origin_daily.amount_won
        )
        IS DISTINCT FROM (
            EXCLUDED.volume_kg,
            EXCLUDED.amount_won
        )
    """)

    changed = cur.rowcount

    cur.execute("""
        SELECT
            COUNT(*),
            COUNT(DISTINCT market_mcls),
            COUNT(DISTINCT origin_sido),
            MIN(trade_date),
            MAX(trade_date),
            SUM(volume_kg),
            SUM(amount_won)
        FROM trade_origin_daily
    """)

    stats = cur.fetchone()

    expected_count = len(result)
    expected_qty = result["volume_kg"].sum()
    expected_amount = sum(
        int(v) for v in result["amount_won"]
    )

    if stats[0] != expected_count:
        raise RuntimeError("최종 행 수 불일치")

    if stats[5] != expected_qty:
        raise RuntimeError("최종 거래량 합계 불일치")

    if stats[6] != expected_amount:
        raise RuntimeError("최종 거래금액 합계 불일치")

    print("[ORIGIN] 최종 행 수 및 합계 검증 통과")

    return changed, stats


def main():

    start = time.perf_counter()

    print("=" * 50)
    print("가락시장 산지별 거래량 PostgreSQL 적재")
    print("=" * 50)

    with get_connection() as conn:
        with conn.cursor() as cur:

            cur.execute("SELECT current_database()")

            if cur.fetchone()[0] != "gallae_v3":
                raise RuntimeError("허용되지 않은 DB")

            cur.execute("SET LOCAL lock_timeout = '10s'")
            cur.execute("SET LOCAL statement_timeout = '300s'")

            targets = get_targets(cur)

            result = prepare_data(targets)

            changed, stats = load_data(
                cur, result
            )

    (
        total,
        classes,
        origins,
        first,
        last,
        qty,
        amount
    ) = stats

    print(
        f"[ORIGIN] 신규 삽입 및 변경: "
        f"{changed:,}행"
    )

    print(
        f"[ORIGIN] DB 전체 데이터: "
        f"{total:,}행"
    )

    print(f"[ORIGIN] DB 중분류: {classes}개")
    print(f"[ORIGIN] DB 산지: {origins}개")

    print(
        f"[ORIGIN] DB 날짜 범위: "
        f"{first} ~ {last}"
    )

    print(f"[ORIGIN] DB 전체 거래량: {qty:,}kg")
    print(f"[ORIGIN] DB 전체 거래금액: {amount:,}원")

    elapsed = time.perf_counter() - start

    print(
        f"[ORIGIN] 적재 성공 "
        f"({elapsed:.2f}초)"
    )


if __name__ == "__main__":
    main()
