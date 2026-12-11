"""
앙상블: LightGBM version_8 예측에 다른 모델을 섞으면 더 나아지는가

  python ensemble.py                  # compare_models.py 결과(results_compare/)로 실행

방법
  - 섞는 방식: log 변화 예측의 가중 평균  pred = w × LightGBM + (1 − w) × 다른 모델   (w = 0, 0.1, …, 1)
  - 기간(h)마다, 짝 모델(선형 회귀·ARIMA·LSTM)마다 w 를 따로 고름
  - 공정한 확인 (version_5~8 과 같은 원칙): 2024 상반기로 w 를 고르고 하반기로 채점
      → 하반기에서 LightGBM 단독보다 나아야 '효과 있음'
  - 시험 2025~: 2024 전체로 고른 w 를 적용해 보고용으로만 채점 (시험 성적으로 w 를 고르지 않음)
  ※ LightGBM 의 검증 예측에는 2024 전체로 고른 기간별 편향 보정이 이미 들어 있어, 검증에서 LightGBM 이 조금 유리함

결과: results_compare/ensemble.csv (h × 짝 모델 × 고른 w × 상반기로 고른 w × 하반기·시험 MAPE)
"""
import argparse, sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import train_model as tm  # noqa: E402

W = np.round(np.arange(0, 1.0001, 0.1), 1)
H1_END = pd.Timestamp("2024-06-30")


def mape(d, logpred):
    return tm.scores(d["actual"].to_numpy(), (d["price"] * np.exp(logpred)).to_numpy(), d["price"].to_numpy())[0]


def best_w(d, a, b):
    vals = [(mape(d, w * d[a] + (1 - w) * d[b]), w) for w in W]
    return min(vals)[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(HERE / "results_compare"))
    a = ap.parse_args()
    d = Path(a.dir)
    v = pd.read_csv(d / "predictions_valid.csv", encoding="utf-8-sig", parse_dates=["date"])
    te = pd.read_csv(d / "predictions_test.csv", encoding="utf-8-sig", parse_dates=["date"])
    base = "LightGBM v8"
    partners = [m for m in ("선형 회귀", "ARIMA", "LSTM", "Transformer") if m in v.columns]
    rows = []
    for h in sorted(v["h"].unique()):
        vh, th = v[v["h"] == h], te[te["h"] == h]
        tgt = vh["date"] + pd.Timedelta(days=int(h))
        first, second = vh[tgt <= H1_END], vh[vh["date"] > H1_END]
        for p in partners:
            w_half = best_w(first, base, p)
            w_all = best_w(vh, base, p)
            rows.append({
                "h": h, "짝 모델": p,
                "w(상반기로 고름)": w_half,
                "하반기 LightGBM 단독": round(mape(second, second[base]), 3),
                "하반기 앙상블": round(mape(second, w_half * second[base] + (1 - w_half) * second[p]), 3),
                "w(2024 전체로 고름)": w_all,
                "시험 LightGBM 단독": round(mape(th, th[base]), 3),
                "시험 앙상블": round(mape(th, w_all * th[base] + (1 - w_all) * th[p]), 3),
            })
    r = pd.DataFrame(rows)
    r["하반기 개선(%p)"] = (r["하반기 LightGBM 단독"] - r["하반기 앙상블"]).round(3)
    r["시험 개선(%p)"] = (r["시험 LightGBM 단독"] - r["시험 앙상블"]).round(3)
    r.to_csv(d / "ensemble.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 200)
    print("[앙상블: w = LightGBM 비중 · 판단은 '하반기 개선' (상반기로 고르고 하반기로 채점) · 변동 수준 ±0.05%p]")
    print(r[["h", "짝 모델", "w(상반기로 고름)", "하반기 LightGBM 단독", "하반기 앙상블", "하반기 개선(%p)",
             "w(2024 전체로 고름)", "시험 LightGBM 단독", "시험 앙상블", "시험 개선(%p)"]].to_string(index=False))
    good = r[r["하반기 개선(%p)"] > 0.05]
    print("\n하반기에서 0.05%p 넘게 나아진 (기간, 짝 모델): " +
          (", ".join(f"{int(x.h)}일·{x['짝 모델']}" for _, x in good.iterrows()) if len(good) else "없음 → 앙상블 효과 없음"))
    print(f"\n저장: {d / 'ensemble.csv'}")


if __name__ == "__main__":
    main()
