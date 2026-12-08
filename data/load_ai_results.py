import argparse
import time

from db_config import get_connection

from load_ai_common import (
    configure_run,
    verify_snapshot,
    check_database
)

import load_predictions
import load_model_scores
import load_model_score_summary


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="적재 및 검증 후 롤백"
    )

    parser.add_argument(
        "--run-dir",
        required=True,
        help="AI 결과 스냅샷 폴더"
    )

    args = parser.parse_args()

    configure_run(args.run_dir)

    start = time.monotonic()

    print("=" * 60)
    print("AI 결과 통합 PostgreSQL 적재 시작")
    print("=" * 60)

    manifest = verify_snapshot()

    with get_connection() as conn:

        with conn.cursor() as cur:

            check_database(cur)

            # 적재 중 시계열 정보 변경 방지
            cur.execute("""
                LOCK TABLE series
                IN SHARE MODE
            """)

            print("\n[1/6] 예측 데이터 준비")

            predictions = load_predictions.prepare_data(
                cur, manifest
            )

            print("\n[2/6] 품목별 성능 데이터 준비")

            scores = load_model_scores.prepare_data(
                cur, manifest
            )

            print("\n[3/6] 요약 성능 데이터 준비")

            summaries = (
                load_model_score_summary.prepare_data(
                    cur, manifest
                )
            )

            # 적재 전 전체 데이터 검증
            if len(predictions) != int(scores["n"].sum()):
                raise RuntimeError(
                    "전체 평가 표본 수 불일치"
                )

            if len(summaries) != manifest.get(
                "summary_rows", 0
            ):
                raise RuntimeError(
                    "요약 성능 행 수 불일치"
                )

            print("\n[4/6] 예측 결과 적재")

            pred_changed, pred_stats = (
                load_predictions.load_data(
                    cur,
                    predictions,
                    manifest
                )
            )

            print("\n[5/6] 품목별 성능 적재")

            score_changed, score_stats = (
                load_model_scores.load_data(
                    cur,
                    scores,
                    manifest
                )
            )

            print("\n[6/6] 요약 성능 적재")

            summary_changed, summary_total = (
                load_model_score_summary.load_data(
                    cur,
                    summaries,
                    manifest
                )
            )

            # 최종 적재 결과 검증
            if pred_stats[0] != score_stats[2]:
                raise RuntimeError(
                    "최종 평가 표본 수 불일치"
                )

            if pred_stats[0] != manifest["prediction_rows"]:
                raise RuntimeError(
                    "최종 예측 행 수 불일치"
                )

            if score_stats[0] != manifest["score_rows"]:
                raise RuntimeError(
                    "최종 품목별 성능 행 수 불일치"
                )

            if summary_total != manifest.get(
                "summary_rows", 0
            ):
                raise RuntimeError(
                    "최종 요약 성능 행 수 불일치"
                )

            # 적재 중 원본 변경 여부 재검사
            if verify_snapshot() != manifest:
                raise RuntimeError(
                    "적재 중 manifest 변경 감지"
                )

            print("\n[OK] 최종 통합 데이터 검증 완료")

        if args.dry_run:

            conn.rollback()

            print("\n[DB] DRY RUN ROLLBACK")

        else:

            conn.commit()

            print("\n[DB] COMMIT SUCCESS")

    print("\n" + "=" * 60)
    print("AI 결과 통합 적재 검증")
    print("=" * 60)

    print(f"모델: {manifest['db_model']}")
    print(f"예측 유형: {manifest['prediction_type']}")

    print(f"예측 결과: {pred_stats[0]:,}행")
    print(f"예측 신규/변경: {pred_changed:,}행")

    print(f"품목별 성능: {score_stats[0]:,}행")
    print(f"품목별 성능 신규/변경: {score_changed:,}행")

    print(f"요약 성능: {summary_total:,}행")
    print(f"요약 성능 신규/변경: {summary_changed:,}행")

    total = (
        pred_stats[0]
        + score_stats[0]
        + summary_total
    )

    changed = (
        pred_changed
        + score_changed
        + summary_changed
    )

    print(f"전체 적재 대상: {total:,}행")
    print(f"전체 신규/변경: {changed:,}행")

    elapsed = time.monotonic() - start

    mode = "DRY RUN" if args.dry_run else "COMMIT"

    print(
        f"\nLOAD AI RESULTS SUCCESS "
        f"({mode}, {elapsed:.2f}초)"
    )


if __name__ == "__main__":
    main()
