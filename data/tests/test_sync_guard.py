
import sys
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1])
)

from db_config import get_connection
from sync_guard import check_missing_rows


def run_test(
    name,
    cur,
    staging_ids,
    expected_error=None
):

    print("\n" + "=" * 60)
    print(f"[TEST] {name}")
    print("=" * 60)

    cur.execute(
        "TRUNCATE pg_temp.staging_market_map"
    )

    cur.executemany(
        """
        INSERT INTO pg_temp.staging_market_map
            (item_id, market_mcls)
        VALUES (%s, %s)
        """,
        staging_ids
    )

    try:

        result = check_missing_rows(
            cur,
            "item_market_map"
        )

    except RuntimeError as exc:

        print(f"[ERROR] {exc}")

        if (
            expected_error is not None
            and expected_error in str(exc)
        ):

            print("[PASS] 예상한 오류 발생")
            return True

        print("[FAIL] 예상하지 못한 오류")
        return False

    if expected_error is not None:

        print("[FAIL] 누락을 차단하지 못함")
        return False

    if result != 0:

        print("[FAIL] 예상하지 못한 누락 건수")
        return False

    print("[PASS] 정상 통과")
    return True


def main():

    results = []

    with get_connection() as conn:

        try:

            with conn.cursor() as cur:

                # 실제 테이블과 이름이 같은
                # 세션 전용 임시 테이블 생성
                cur.execute("""
                    CREATE TEMP TABLE item_market_map (
                        item_id BIGINT PRIMARY KEY,
                        market_mcls VARCHAR(50)
                    ) ON COMMIT DROP
                """)

                cur.execute("""
                    CREATE TEMP TABLE staging_market_map (
                        item_id BIGINT PRIMARY KEY,
                        market_mcls VARCHAR(50)
                    ) ON COMMIT DROP
                """)

                # 임시 테이블 우선 참조
                cur.execute("""
                    SET LOCAL search_path
                    TO pg_temp, public
                """)

                cur.execute("""
                    INSERT INTO pg_temp.item_market_map
                    VALUES
                        (1, '배추'),
                        (2, '사과'),
                        (3, '양파')
                """)

                results.append(run_test(
                    "TEST 1: 동일한 데이터",
                    cur,
                    [
                        (1, "배추"),
                        (2, "사과"),
                        (3, "양파")
                    ]
                ))

                results.append(run_test(
                    "TEST 2: 신규 데이터 추가",
                    cur,
                    [
                        (1, "배추"),
                        (2, "사과"),
                        (3, "양파"),
                        (4, "감자")
                    ]
                ))

                results.append(run_test(
                    "TEST 3: 기존 데이터 누락",
                    cur,
                    [
                        (1, "배추"),
                        (2, "사과")
                    ],
                    expected_error="누락 감지"
                ))

                results.append(run_test(
                    "TEST 4: 빈 임시 테이블",
                    cur,
                    [],
                    expected_error="비어 있습니다"
                ))

                results.append(run_test(
                    "TEST 5: 기존 데이터 값 변경",
                    cur,
                    [
                        (1, "배추"),
                        (2, "사과"),
                        (3, "대파")
                    ]
                ))

        finally:

            # 테스트 작업 전체 롤백
            conn.rollback()

            print("\n[SAFE] 테스트 트랜잭션 롤백 완료")

    success = sum(results)

    print("\n" + "=" * 60)
    print("누락 감지 테스트 최종 결과")
    print("=" * 60)
    print(f"성공: {success}/{len(results)}")

    if success != 5:

        print("[FAIL] 테스트 실패")
        return 1

    print("[SUCCESS] 모든 테스트 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
