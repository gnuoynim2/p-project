"""
매일 예측(LIVE)의 실제 가격(actual_price) 채우기

  python fill_actual_prices.py                    # DB 의 LIVE 예측 중 목표일이 지난 것에 실제 가격 채움
  python fill_actual_prices.py --dry-run          # 채운 뒤 되돌림 (DB 변경 없음)
  python fill_actual_prices.py --check-backtest backend_export_version_8/prediction_db.csv
                                                  # DB 없이: 백테스트 실제 가격과 같은 방식인지 검사

실제 가격 = 학습(train_model.py)의 정답과 같은 규칙
  - 목표일(target_date)의 도매가를 학습 때 kg 환산값으로 나눈 원/kg (kg 환산이 안 되는 품목은 원래 단위)
  - 목표일에 가격이 없으면(주말·휴일·미조사) 비워 둠
  - 품종 전환이 있는 시계열(배추·무 제철 등)은 기준일과 목표일의 품종이 다르면 비워 둠
읽는 자료: data/clean/series.csv, price_daily.csv, season_switch.csv (predict_today.py 와 같음)
          + model_package_<버전>/structure.json (kg 환산), series_ids.csv
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent


def price_table(data, pkg):
    """시계열(sid)·날짜별 학습과 같은 가격(원/kg)과 품종"""
    c = Path(data) / "clean"
    for f in ("series.csv", "price_daily.csv"):
        if not (c / f).exists():
            sys.exit(f"파일이 없습니다: {c / f}  (--data 확인)")
    sr = pd.read_csv(c / "series.csv", encoding="utf-8-sig")
    p = pd.read_csv(c / "price_daily.csv", encoding="utf-8-sig", parse_dates=["date"])
    ids = pd.read_csv(pkg / "series_ids.csv", encoding="utf-8-sig")
    kg = json.loads((pkg / "structure.json").read_text(encoding="utf-8"))["kg"]
    d = p.drop(columns="unit").merge(sr[["series_id", "market", "sid"]], on="series_id")
    d = d[(d["market"] == "도매") & d["sid"].isin(ids["sid"])].copy()
    k = d["sid"].map(kg).astype(float)
    d["price"] = np.where(k.notna(), d["price"] / k, d["price"])
    sw_path = c / "season_switch.csv"
    switched = set()
    if sw_path.exists():
        sw = pd.read_csv(sw_path, encoding="utf-8-sig")
        switched = set(sw.dropna(subset=["ratio"])["sid"])
    return d[["sid", "date", "price", "kind_used"]], switched


def lookup(rows, prices, switched):
    """rows: sid, base_date, target_date → 실제 가격 (규칙에 안 맞으면 NaN)"""
    r = rows.copy()
    r["base_date"], r["target_date"] = pd.to_datetime(r["base_date"]), pd.to_datetime(r["target_date"])
    pk = prices.set_index(["sid", "date"])
    t = pk.reindex(pd.MultiIndex.from_arrays([r["sid"], r["target_date"]]))
    b = pk.reindex(pd.MultiIndex.from_arrays([r["sid"], r["base_date"]]))
    act = t["price"].to_numpy(dtype=float).copy()
    cross = r["sid"].isin(switched).to_numpy() & pd.notna(t["kind_used"].to_numpy()) & \
        (t["kind_used"].to_numpy() != b["kind_used"].to_numpy())
    act[cross] = np.nan
    return np.round(act, 1)


def check_backtest(path, prices, switched):
    bt = pd.read_csv(path, encoding="utf-8-sig")
    if "sid" not in bt:
        sys.exit("백테스트 파일에 sid 열이 없습니다 (export_for_backend.py 결과를 쓰세요)")
    got = lookup(bt[["sid", "base_date", "target_date"]], prices, switched)
    diff = np.abs(got - bt["actual_price"].to_numpy())
    same = diff <= 0.11
    print(f"[검사] 백테스트 {len(bt):,}행: 실제 가격 같음 {int(same.sum()):,} · 다름 {int((~same & ~np.isnan(got)).sum()):,} "
          f"· 이번 계산은 빈칸 {int(np.isnan(got).sum()):,}")
    if (~same).any():
        print(bt.loc[~same, ["sid", "base_date", "target_date", "actual_price"]].assign(이번=got[~same]).head(10).to_string(index=False))
    print("  → 학습과 같은 방식" if same.all() else "  → 차이 있음")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", default=str(BASE_DIR / "model_package_version_8"))
    ap.add_argument("--data", default=str(BASE_DIR / "data"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--check-backtest", default=None, help="DB 대신 백테스트 파일로 계산 방식 검사")
    a = ap.parse_args()
    pkg = Path(a.package)
    if not (pkg / "structure.json").exists():
        sys.exit(f"모델 패키지가 없습니다: {pkg}")
    prices, switched = price_table(a.data, pkg)
    last = prices["date"].max()
    if a.check_backtest:
        check_backtest(a.check_backtest, prices, switched)
        return

    from db_config import get_connection
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT p.series_id, s.market, s.sid, p.base_date, p.horizon_days, p.target_date, p.model
                FROM prediction p JOIN series s USING (series_id)
                WHERE p.prediction_type = 'LIVE' AND p.actual_price IS NULL AND p.target_date <= %s
            """, (last.date(),))
            rows = pd.DataFrame(cur.fetchall(), columns=["series_id", "market", "sid", "base_date", "horizon_days",
                                                         "target_date", "model"])
            print(f"도매가 자료 마지막 날 {last.date()} · 목표일이 지났는데 실제 가격이 빈 LIVE 예측 {len(rows):,}행")
            if rows.empty:
                print("채울 것 없음")
                return
            rows = rows[rows["market"] == "도매"]
            rows["actual"] = lookup(rows, prices, switched)
            fill = rows[rows["actual"].notna()]
            cur.executemany("""
                UPDATE prediction SET actual_price = %s
                WHERE series_id = %s AND base_date = %s AND horizon_days = %s AND model = %s
                  AND prediction_type = 'LIVE' AND actual_price IS NULL
            """, [(float(r.actual), int(r.series_id), r.base_date, int(r.horizon_days), r.model)
                  for r in fill.itertuples(index=False)])
            print(f"  채움 {len(fill):,}행 · 비워 둠 {len(rows) - len(fill):,}행 (목표일 가격 없음: 주말·휴일·미조사, 또는 품종 전환)")
            if a.dry_run:
                conn.rollback()
                print("[dry-run] 되돌림, DB 변경 없음")
                return
        conn.commit()
    print("완료")


if __name__ == "__main__":
    main()
