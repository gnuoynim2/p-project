"""
다른 모델과 비교: 기준선 ①② · 선형 회귀(Ridge) · ARIMA · (LSTM) · LightGBM version_8

  python compare_models.py                        # 본 실행 (몇 분)
  python compare_models.py --fast                 # 빠른 시험 (품목 10개)
  python compare_models.py --lstm results_compare/lstm_predictions.csv   # compare_lstm.py 결과까지 같이 비교

같은 조건으로 비교한다
  - 같은 학습 표(data/train_wholesale.csv.gz), 같은 기간 나누기: 학습 ≤2023 · 검증 2024 · 시험 2025~
  - 같은 정답(log(h일 뒤 가격 ÷ 오늘 가격))과 같은 채점(train_model.scores: MAPE, 방향 적중)
  - 모든 모델이 예측을 낸 같은 행만 채점 (공통 행)
  - LightGBM 은 다시 학습하지 않고 results_wholesale_version_8 의 예측을 불러옴
    (검증: predictions_valid.csv 의 모델 예측 × 기간별 편향 보정 / 시험: predictions_test.csv)

모델
  선형 회귀(Ridge): LightGBM 과 같은 입력 53개. 빈칸은 학습 기간 중앙값 + '빈칸이었음' 표시 열,
                   부류·시계열은 원-핫. 규제 세기는 검증 2024 로 고름
  ARIMA(p,1,0):    시계열마다 하루 단위 로그 가격 변화의 자기회귀. 다른 정보 없이 자기 과거만 봄.
                   p(1~14)는 학습 기간 AIC 로 고르고, 계수는 학습 기간(≤2023)으로만 추정
                   (주말·휴일은 직전 가격으로 채운 달력 날짜 기준)

결과: results_compare/
  metrics.csv              모델 × 기간(검증/시험) × h × 부류 · MAPE · 방향 적중 · 행 수
  predictions_valid.csv    검증 2024 의 모델별 예측 (앙상블에서 섞는 비율을 정할 때 씀)
  predictions_test.csv     시험 2025~ 의 모델별 예측
  compare_mape.png         기간별 MAPE 그래프
"""
import argparse, sys, time, warnings
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import train_model as tm  # noqa: E402  (같은 기간·특징·채점 함수를 그대로 씀)

ALL_H = tm.ALL_H
MODELS_ORDER = ["기준선① 오늘 가격", "기준선② 작년 흐름", "선형 회귀", "ARIMA", "LSTM", "Transformer", "LightGBM v8"]


# ── 자료 ─────────────────────────────────────────────────────────────────
def load_table(fast):
    t = pd.read_csv(tm.DATA / "train_wholesale.csv.gz", parse_dates=["date"], low_memory=False)
    t = t[t["price"] > 0].reset_index(drop=True).copy()
    if fast:
        keep = t.groupby("sid").size().sort_values(ascending=False).index[:10]
        t = t[t["sid"].isin(keep)].reset_index(drop=True)
    feats = [c for c in t.columns if c not in tm.DROP and not (c.startswith("y") and c[1:].isdigit())]
    if not tm.USE_SHORT:
        feats = [c for c in feats if c not in tm.SHORT_FEATS]
    return t, feats


def masks(t, h):
    y = t[f"y{h}"]
    tgt_date = t["date"] + pd.Timedelta(days=h)
    has = y.notna() & (y > 0)
    tr = has & (tgt_date <= tm.TRAIN_END)
    va = has & (t["date"] > tm.TRAIN_END) & (tgt_date <= tm.VALID_END)
    te = has & (t["date"] > tm.VALID_END)
    return y, tr, va, te


# ── 선형 회귀 ───────────────────────────────────────────────────────────────
def ridge_design(t, feats, train_rows):
    num = [c for c in feats if pd.api.types.is_numeric_dtype(t[c])]
    X = t[num].astype(float).replace([np.inf, -np.inf], np.nan)
    med = X[train_rows].median()
    # 학습 기간에 값이 거의 없는 열(정산정보 2018~ 등)은 중앙값이 없을 수 있음 → 0
    med = med.fillna(0.0)
    miss = X.isna()
    miss_cols = [c for c in num if miss.loc[train_rows, c].any() or miss[c].any()]
    X = X.fillna(med)
    # 극단값이 직선 모델을 흔들지 않게 학습 기간 0.5~99.5% 로 자름
    lo, hi = X[train_rows].quantile(0.005), X[train_rows].quantile(0.995)
    X = X.clip(lo, hi, axis=1)
    mu, sd = X[train_rows].mean(), X[train_rows].std().replace(0, 1).fillna(1)
    X = (X - mu) / sd
    M = miss[miss_cols].astype(float).add_suffix("_na")
    D = pd.get_dummies(t[["category", "sid"]].astype(str), prefix=["cat", "sid"], dtype=float)
    return pd.concat([X, M, D], axis=1).to_numpy(dtype=np.float32)


def run_ridge(t, feats, h, y, tr, va):
    from sklearn.linear_model import Ridge
    with np.errstate(divide="ignore", invalid="ignore"):
        target = np.log(y / t["price"])
    Xall = ridge_design(t, feats, tr)
    best = None
    for alpha in (1.0, 10.0, 100.0, 1000.0, 1e4, 1e5):
        m = Ridge(alpha=alpha).fit(Xall[tr.to_numpy()], target[tr].to_numpy())
        p = m.predict(Xall[va.to_numpy()])
        mape = tm.scores(y[va].to_numpy(), (t.loc[va, "price"] * np.exp(p)).to_numpy(), t.loc[va, "price"].to_numpy())[0]
        if best is None or mape < best[0]:
            best = (mape, alpha, m)
    _, alpha, m = best
    print(f"    선형 회귀: 규제 세기 {alpha:g} (검증 MAPE 최소)")
    return pd.Series(m.predict(Xall), index=t.index)


# ── ARIMA(p,1,0) ─────────────────────────────────────────────────────────────
def ar_fit(r, max_p=14):
    """r: 학습 기간 일별 로그 변화 (빈칸 없음). AIC 로 p 를 고르고 (절편, 계수) 반환."""
    best = None
    n_all = len(r)
    for p in range(1, max_p + 1):
        if n_all <= p + 30:
            break
        Y = r[p:]
        X = np.column_stack([np.ones(len(Y))] + [r[p - i:n_all - i] for i in range(1, p + 1)])
        coef, *_ = np.linalg.lstsq(X, Y, rcond=None)
        resid = Y - X @ coef
        s2 = max(float(np.mean(resid ** 2)), 1e-12)
        aic = len(Y) * np.log(s2) + 2 * (p + 1)
        if best is None or aic < best[0]:
            best = (aic, p, coef)
    if best is None:
        return None
    return best[1], best[2]


def run_arima(t, horizons):
    """시계열마다 학습 기간으로 AR 계수를 정하고, 모든 날짜에서 1~28일 뒤 누적 로그 변화를 예측."""
    out = {h: pd.Series(np.nan, index=t.index) for h in horizons}
    hmax = max(horizons)
    chosen = []
    for sid, g in t.groupby("sid"):
        s = g.set_index("date")["price"].sort_index()
        s = s[~s.index.duplicated()]
        full = np.log(s.reindex(pd.date_range(s.index.min(), s.index.max())).ffill())
        r = full.diff()
        train_r = r[(r.index <= tm.TRAIN_END)].dropna().to_numpy()
        fit = ar_fit(train_r) if len(train_r) > 60 else None
        if fit is None:
            continue
        p, coef = fit
        chosen.append(p)
        c, phi = coef[0], coef[1:]
        rv = r.fillna(0.0).to_numpy()
        pos = full.index.get_indexer(g["date"])
        # 각 기준일에서 최근 p 개의 변화 (가장 최근이 앞)
        lags = np.zeros((len(pos), p))
        for i in range(p):
            idx = pos - i
            lags[:, i] = np.where(idx >= 1, rv[np.clip(idx, 0, len(rv) - 1)], 0.0)
        cum = np.zeros(len(pos))
        for j in range(1, hmax + 1):
            nxt = c + lags @ phi
            cum += nxt
            lags = np.column_stack([nxt, lags[:, :-1]]) if p > 1 else nxt[:, None]
            if j in out:
                out[j].loc[g.index] = cum
    if chosen:
        print(f"    ARIMA: 시계열 {len(chosen)}개 · 고른 p 중앙값 {int(np.median(chosen))} (범위 {min(chosen)}~{max(chosen)})")
    return out


# ── LightGBM version_8 결과 불러오기 ─────────────────────────────────────────
def load_lgbm(results):
    res = Path(results)
    need = [res / "predictions_valid.csv", res / "predictions_test.csv", res / "bias.csv"]
    miss = [str(p) for p in need if not p.exists()]
    if miss:
        sys.exit("LightGBM 결과 파일이 없습니다: " + ", ".join(miss) + "\n  --results 로 results_wholesale_version_8 폴더를 지정하세요.")
    bias = pd.read_csv(res / "bias.csv", encoding="utf-8-sig").set_index("h")["shift_log"]
    v = pd.read_csv(res / "predictions_valid.csv", encoding="utf-8-sig", parse_dates=["date"])
    v["lgb"] = np.log(v["pred_model"] / v["price"]) + v["h"].map(bias).fillna(0.0)
    te = pd.read_csv(res / "predictions_test.csv", encoding="utf-8-sig", parse_dates=["date"])
    te["lgb"] = np.log(te["pred"] / te["price"])
    cols = ["series_id", "date", "h", "lgb"]
    return pd.concat([v[cols], te[cols]], ignore_index=True)


# ── 채점 ────────────────────────────────────────────────────────────────────
def score_table(df, models):
    rows = []
    for (period, h), g in df.groupby(["기간", "h"]):
        for cat, gg in [("전체", g)] + list(g.groupby("category")):
            y, price = gg["actual"].to_numpy(), gg["price"].to_numpy()
            for m in models:
                mape, direc, n = tm.scores(y, price * np.exp(gg[m].to_numpy()), price)
                rows.append({"기간": period, "h": h, "부류": cat, "모델": m, "MAPE": round(mape, 3),
                             "방향적중": round(direc, 1) if pd.notna(direc) else np.nan, "n": n})
    return pd.DataFrame(rows)


def main():
    warnings.filterwarnings("ignore")
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=str(HERE / "results_wholesale_version_8"))
    ap.add_argument("--h", default=",".join(map(str, ALL_H)))
    ap.add_argument("--lstm", default=None, help="(예전) compare_lstm.py 가 만든 lstm_predictions.csv")
    ap.add_argument("--deep", nargs="*", default=[], help="compare_deep.py 결과 (deep_lstm.csv, deep_transformer.csv)")
    ap.add_argument("--fast", action="store_true", help="빠른 시험: 행이 많은 품목 10개만")
    ap.add_argument("--out", default=str(HERE / "results_compare"))
    a = ap.parse_args()
    horizons = [int(x) for x in a.h.split(",") if x.strip()]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    print("데이터 읽는 중…")
    t, feats = load_table(a.fast)
    print(f"  {len(t):,}행 · 시계열 {t['sid'].nunique()}개 · 특징 {len(feats)}개" + (" · 빠른 시험" if a.fast else ""))
    lgbm = load_lgbm(a.results)
    lstm = None
    if a.lstm:
        lstm = pd.read_csv(a.lstm, encoding="utf-8-sig", parse_dates=["date"])
        print(f"  LSTM 예측 {len(lstm):,}행 불러옴")

    print("ARIMA 계수 추정 중 (시계열마다)…")
    arima = run_arima(t, horizons)

    parts = []
    for h in horizons:
        y, tr, va, te = masks(t, h)
        print(f"\n[{h}일 뒤] 학습 {tr.sum():,} · 검증 {va.sum():,} · 시험 {te.sum():,}행")
        ridge = run_ridge(t, feats, h, y, tr, va)
        season = tm.seasonal_baseline(t, h)
        with np.errstate(divide="ignore", invalid="ignore"):
            season_log = np.log(season / t["price"])
        for period, mask in (("검증 2024", va), ("시험 2025~", te)):
            d = t.loc[mask, ["series_id", "date", "sid", "category", "price"]].copy()
            d["h"], d["기간"], d["actual"] = h, period, y[mask]
            d["기준선① 오늘 가격"] = 0.0
            d["기준선② 작년 흐름"] = season_log[mask]
            d["선형 회귀"] = ridge[mask]
            d["ARIMA"] = arima[h][mask]
            parts.append(d)
    df = pd.concat(parts, ignore_index=True)
    df = df.merge(lgbm.rename(columns={"lgb": "LightGBM v8"}), on=["series_id", "date", "h"], how="left")
    models = ["기준선① 오늘 가격", "기준선② 작년 흐름", "선형 회귀", "ARIMA", "LightGBM v8"]
    if lstm is not None:
        df = df.merge(lstm[["series_id", "date", "h", "lstm"]].rename(columns={"lstm": "LSTM"}),
                      on=["series_id", "date", "h"], how="left")
        models.insert(4, "LSTM")
    for f in a.deep:
        dp = pd.read_csv(f, encoding="utf-8-sig", parse_dates=["date"])
        for mname, g in dp.groupby("model"):
            df = df.merge(g[["series_id", "date", "h", "pred"]].rename(columns={"pred": mname}),
                          on=["series_id", "date", "h"], how="left")
            models.insert(len(models) - 1, mname)
            print(f"  {mname} 예측 {len(g):,}행 불러옴")

    # 공통 행: 모든 모델이 예측을 낸 행만 (작년 흐름은 1년 전 자료가 없으면 빔 → 공통 행에서 제외하지 않고 따로 셈)
    core = [m for m in models if m != "기준선② 작년 흐름"]
    common = df[core].notna().all(axis=1) & np.isfinite(df[core]).all(axis=1)
    print(f"\n공통 행: {int(common.sum()):,} / {len(df):,} (모든 모델이 예측을 낸 행)")
    dfc = df[common].copy()
    m = score_table(dfc, models)
    m.to_csv(out / "metrics.csv", index=False, encoding="utf-8-sig")
    keep = ["series_id", "date", "sid", "category", "h", "price", "actual"] + models
    for period, name in (("검증 2024", "predictions_valid.csv"), ("시험 2025~", "predictions_test.csv")):
        x = dfc[dfc["기간"] == period][keep].copy()
        x[models] = x[models].round(6)
        x.to_csv(out / name, index=False, encoding="utf-8-sig")

    for period in ("검증 2024", "시험 2025~"):
        piv = m[(m["기간"] == period) & (m["부류"] == "전체")].pivot(index="모델", columns="h", values="MAPE")
        piv = piv.reindex([x for x in MODELS_ORDER if x in piv.index])
        print(f"\n[{period} · 전체 MAPE(%) · 낮을수록 정확]")
        print(piv.round(2).to_string())
    te = m[(m["기간"] == "시험 2025~") & (m["부류"] == "전체")]
    print("\n[시험 2025~ · 방향 적중(%) · 3% 이상 움직인 경우]")
    print(te.pivot(index="모델", columns="h", values="방향적중").reindex([x for x in MODELS_ORDER if x in te["모델"].unique()]).round(1).to_string())
    for h in (7, 28):
        if h in horizons:
            c = m[(m["기간"] == "시험 2025~") & (m["h"] == h) & (m["부류"] != "전체")]
            print(f"\n[시험 2025~ · {h}일 뒤 · 부류별 MAPE(%)]")
            print(c.pivot(index="모델", columns="부류", values="MAPE").reindex([x for x in MODELS_ORDER if x in c["모델"].unique()]).round(2).to_string())

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        for fam in ("Malgun Gothic", "AppleGothic", "Noto Sans CJK KR", "NanumGothic"):
            try:
                matplotlib.font_manager.findfont(fam, fallback_to_default=False)
                plt.rcParams["font.family"] = fam
                break
            except Exception:
                pass
        plt.rcParams["axes.unicode_minus"] = False
        fig, ax = plt.subplots(figsize=(8, 4.5))
        for name in [x for x in MODELS_ORDER if x in models]:
            g = te[te["모델"] == name].sort_values("h")
            ax.plot(g["h"], g["MAPE"], marker="o", lw=2.5 if name == "LightGBM v8" else 1.4, label=name)
        ax.set_xlabel("며칠 뒤"); ax.set_ylabel("MAPE (%)"); ax.set_title("시험 2025~ 모델별 오차 (낮을수록 정확)")
        ax.set_xticks(horizons); ax.grid(alpha=.3); ax.legend()
        fig.tight_layout(); fig.savefig(out / "compare_mape.png", dpi=150)
    except Exception as e:
        print(f"(그래프 생략: {e})")
    print(f"\n결과 저장: {out}  (총 {time.time() - t0:.0f}초)")


if __name__ == "__main__":
    main()
