"""
매일 예측(LIVE) 결과 → PostgreSQL prediction 표 적재

  python load_live_predictions.py                 # live_export 에서 가장 최근 기준일 파일
  python load_live_predictions.py --file live_export/prediction_live_2026-12-08.csv
  python load_live_predictions.py --dry-run       # 검사·적재 후 되돌림 (DB 변경 없음)

- predict_today.py 가 만든 prediction_live_<기준일>.csv 를 넣음
- DB series_id 는 market + sid 로 찾음 (파일의 series_id 는 AI 번호라 쓰지 않음)
- 키 (series_id, base_date, horizon_days, model, prediction_type) 가 같으면 덮어씀 → 다시 실행해도 중복 없음
- 검사 하나라도 실패하면 아무것도 넣지 않고 종료 코드 1
- DB 접속은 db_config.get_connection (백엔드 파이프라인과 같음)
- 같은 기준일의 예측 이유 파일(factors_live_<기준일>.csv)이 있으면 forecast_factor 표에도 넣음 (--no-factors 로 끔)
"""
import argparse
import math
import sys
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
HORIZONS = {1, 2, 3, 4, 5, 6, 7, 14, 21, 28}
COLS = ["sid", "market", "base_date", "horizon_days", "target_date", "model", "run_type",
        "pred_price", "pred_low80", "pred_high80", "pred_low90", "pred_high90", "price_unit"]


def newest_file():
    files = sorted((BASE_DIR / "live_export").glob("prediction_live_*.csv"))
    if not files:
        sys.exit("live_export 에 prediction_live_*.csv 가 없습니다. predict_today.py 를 먼저 실행하세요.")
    return files[-1]                                   # 파일 이름이 날짜라 이름 순 = 날짜 순


def check(df, path):
    miss = [c for c in COLS if c not in df.columns]
    if miss:
        sys.exit(f"{path.name}: 열이 없습니다 {miss}")
    errs = []
    if df.empty:
        errs.append("행이 없음")
    if (df["run_type"] != "LIVE").any():
        errs.append("run_type 이 LIVE 가 아닌 행")
    if df["base_date"].nunique() != 1:
        errs.append(f"기준일이 여러 개 {sorted(df['base_date'].unique())[:3]}")
    if not df["horizon_days"].isin(HORIZONS).all():
        errs.append("예측 기간이 1~7·14·21·28 이 아닌 행")
    num = ["pred_price", "pred_low80", "pred_high80", "pred_low90", "pred_high90"]
    if df[num].isna().any().any() or (df["pred_price"] <= 0).any():
        errs.append("예측값이 비었거나 0 이하인 행")
    bad = ((df["pred_low80"] > df["pred_price"]) | (df["pred_price"] > df["pred_high80"]) |
           (df["pred_low90"] > df["pred_low80"]) | (df["pred_high80"] > df["pred_high90"]))
    if bad.any():
        errs.append(f"범위 순서 오류 {int(bad.sum())}행")
    if df.duplicated(["market", "sid", "horizon_days", "model"]).any():
        errs.append("같은 품목·기간이 두 번 나오는 행")
    if errs:
        sys.exit(f"{path.name} 검사 실패 → 적재하지 않음: " + " / ".join(errs))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=None, help="기본: live_export 의 가장 최근 파일")
    ap.add_argument("--dry-run", action="store_true", help="적재 후 되돌림")
    ap.add_argument("--no-factors", action="store_true", help="예측 이유(forecast_factor)는 넣지 않음")
    a = ap.parse_args()
    path = Path(a.file) if a.file else newest_file()
    if not path.is_absolute():
        path = BASE_DIR / path
    df = pd.read_csv(path, encoding="utf-8-sig")
    check(df, path)
    base = df["base_date"].iat[0]
    print(f"파일: {path.name} · 기준일 {base} · {len(df):,}행 · 모델 {', '.join(df['model'].unique())}")

    from db_config import get_connection
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT series_id, market, sid FROM series")
            ids = {(m, s): i for i, m, s in cur.fetchall()}
            df["db_id"] = [ids.get((m, s)) for m, s in zip(df["market"], df["sid"])]
            miss = sorted(set(df.loc[df["db_id"].isna(), "sid"]))
            if miss:
                conn.rollback()
                sys.exit(f"DB series 에 없는 품목 {len(miss)}개 → 적재하지 않음: {', '.join(miss[:10])}")

            val = lambda x: None if x is None or (isinstance(x, float) and math.isnan(x)) else x
            rows = [(int(r.db_id), r.base_date, int(r.horizon_days), r.target_date, r.model,
                     float(r.pred_price), float(r.pred_low80), float(r.pred_high80),
                     float(r.pred_low90), float(r.pred_high90), val(r.price_unit))
                    for r in df.itertuples(index=False)]
            cur.executemany("""
                INSERT INTO prediction (series_id, base_date, horizon_days, target_date, model,
                    pred_price, pred_low80, pred_high80, pred_low90, pred_high90, price_unit, prediction_type)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'LIVE')
                ON CONFLICT (series_id, base_date, horizon_days, model, prediction_type) DO UPDATE SET
                    target_date = EXCLUDED.target_date, pred_price = EXCLUDED.pred_price,
                    pred_low80 = EXCLUDED.pred_low80, pred_high80 = EXCLUDED.pred_high80,
                    pred_low90 = EXCLUDED.pred_low90, pred_high90 = EXCLUDED.pred_high90,
                    price_unit = EXCLUDED.price_unit, created_at = now()
            """, rows)

            cur.execute("SELECT count(*) FROM prediction WHERE prediction_type = 'LIVE' AND base_date = %s "
                        "AND model = ANY(%s)", (base, list(df["model"].unique())))
            n = cur.fetchone()[0]
            if n != len(df):
                conn.rollback()
                sys.exit(f"적재 확인 실패: 파일 {len(df)}행인데 DB {n}행 → 되돌림")

            nf = 0
            ff = path.with_name(path.name.replace("prediction_live_", "factors_live_"))
            if not a.no_factors and ff.exists():
                fz = pd.read_csv(ff, encoding="utf-8-sig")
                fz = fz[fz["base_date"] == base]
                fz["db_id"] = [ids.get((m, s)) for m, s in zip(fz["market"], fz["sid"])]
                bad = fz["db_id"].isna() | fz["contribution"].isna()
                if bad.any():
                    conn.rollback()
                    sys.exit(f"{ff.name}: DB 에 없는 품목이나 빈 기여도 {int(bad.sum())}행 → 전부 되돌림")
                cur.executemany("""
                    INSERT INTO forecast_factor (series_id, base_date, horizon_days, model, prediction_type,
                        factor_name, contribution, factor_value)
                    VALUES (%s, %s, %s, %s, 'LIVE', %s, %s, %s)
                    ON CONFLICT (series_id, base_date, horizon_days, model, prediction_type, factor_name)
                    DO UPDATE SET contribution = EXCLUDED.contribution, factor_value = EXCLUDED.factor_value
                """, [(int(r.db_id), r.base_date, int(r.horizon_days), r.model, r.factor_name,
                       float(r.contribution), val(r.factor_value)) for r in fz.itertuples(index=False)])
                nf = len(fz)
            elif not a.no_factors:
                print(f"  (예측 이유 파일 없음: {ff.name} → forecast_factor 는 건너뜀)")

            if a.dry_run:
                conn.rollback()
                print(f"[dry-run] 검사·적재 성공 (예측 {n}행 · 예측 이유 {nf}행) → 되돌림, DB 변경 없음")
                return
        conn.commit()
    print(f"적재 완료: prediction (LIVE, 기준일 {base}) {n:,}행" + (f" · forecast_factor {nf:,}행" if nf else ""))


if __name__ == "__main__":
    main()
