"""
예측 모델 (v0.4): 농산물 도매가 · 1~7·14·21·28일 뒤 · 예측값(점선) + 범위(80%·90%)

  pip install lightgbm scikit-learn pandas matplotlib
  python train_model.py --fast          # 빠른 시험 실행 (나무 수 줄임, 결과는 참고용) — 먼저 이걸로 끝까지 도는지 확인
  python train_model.py                 # 본 실행 (10개 기간 × 모델 5개 = 50번 학습, 오래 걸림)
  python train_model.py --h 7,14,28     # 일부 기간만
  python train_model.py --bands 80      # 범위 하나만 (기본 80,90 둘 다)

입력: data/train_wholesale.csv.gz  (build_dataset.py 로 만든 것)

나누는 방법 (시간 순서, 섞지 않음)
  학습  2016-01 ~ 2023-12  (정답 날짜까지 이 안에 있는 행만)
  검증  2024-01 ~ 2024-12  (조기 종료 + 범위 보정)
  시험  2025-01 ~ 끝       (최종 성적. 모델은 이 기간을 한 번도 보지 않음)

모델 (기간 h마다)
  가운데 값(점선)  LightGBM 회귀: log(h일 뒤 가격 / 오늘 가격)
  범위 아래·위     LightGBM 분위 회귀: 80% 범위 = 10%·90% 지점, 90% 범위 = 5%·95% 지점
  범위 보정        검증 기간(2024)에 실제 가격이 범위에 들어간 비율을 보고 범위 폭을 맞춤 (CQR 방식)
                   → '보정 전'과 '보정 후' 적중률을 둘 다 성적표에 적음
기준선  ① 오늘 가격 그대로   ② 작년 같은 시기 흐름

결과 (results_wholesale/)
  summary_test.csv          ★ 시험 기간 요약: 기간(h) × 부류 · MAPE(기준선①②, 모델), 방향 적중, 범위 적중률·폭
  metrics.csv               검증·시험 기간 전체 성적
  metrics_by_item.csv       시계열별 성적 (has_train=False: 2024년 이후 생겨 학습 자료가 없는 시계열)
  predictions_test.csv      시험 기간 예측값 (예측·범위·기준선·실제)
  prediction_db.csv         ★ DB prediction 테이블 형식 (pred_low80/high80/low90/high90 포함)
  model_score_db.csv        ★ DB model_score 테이블 형식
  calibration.csv           범위 보정값 (매일 예측할 때 같은 값을 씀)
  feature_importance_h*.csv 기간별 중요한 특징
  models/*.txt              학습된 모델 (예: wholesale_h7_mid.txt, wholesale_h7_q10.txt)
  plot_<품목>.png            시험 기간 7일 뒤 예측: 실제 · 점선 · 80% 범위
"""
import argparse
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
TRAIN_END, VALID_END = pd.Timestamp("2023-12-31"), pd.Timestamp("2024-12-31")
ALL_H = [1, 2, 3, 4, 5, 6, 7, 14, 21, 28]
BANDS = {80: (0.10, 0.90), 90: (0.05, 0.95)}
# 가격·물량의 '크기' 자체는 품목마다 달라서 빼고, 비율·변화율만 씀
DROP = {"date", "series_id", "sid", "item_name", "series", "category", "unit", "kind_used", "price", "price_unit",
        "group", "p_lag1", "p_lag7", "p_lag14", "p_lag28", "p_lag91", "p_lag364", "o_price_raw", "w_price_raw",
        "q7", "q28", "kprice7", "wp_q7", "wp_price7", "o_ratio"}


def seasonal_baseline(t, h):
    """작년 같은 시기 흐름: 각 시계열에서 (t+h-364)일과 (t-364)일 가격의 비율."""
    out = []
    for sid, g in t.groupby("sid"):
        s = g.set_index("date")["price"].sort_index()
        full = s.reindex(pd.date_range(s.index.min() - pd.Timedelta(days=400), s.index.max())).ffill(limit=7)
        a = full.reindex(g["date"] + pd.Timedelta(days=h - 364)).to_numpy()
        b = full.reindex(g["date"] - pd.Timedelta(days=364)).to_numpy()
        out.append(pd.Series(g["price"].to_numpy() * a / b, index=g.index))
    return pd.concat(out).reindex(t.index)


def scores(y, pred, price):
    ok = np.isfinite(y) & np.isfinite(pred) & (y > 0)
    y, pred, price = y[ok], pred[ok], price[ok]
    if not len(y):
        return np.nan, np.nan, 0
    mape = np.mean(np.abs(pred - y) / y) * 100
    chg_true, chg_pred = y / price - 1, pred / price - 1
    big = np.abs(chg_true) >= 0.03                      # 3% 이상 움직인 경우만 방향 평가
    direction = np.mean(np.sign(chg_true[big]) == np.sign(chg_pred[big])) * 100 if big.any() else np.nan
    return mape, direction, int(ok.sum())


def coverage(y, lo, hi, price):
    ok = np.isfinite(y) & np.isfinite(lo) & np.isfinite(hi)
    if not ok.any():
        return np.nan, np.nan
    inside = (y[ok] >= lo[ok]) & (y[ok] <= hi[ok])
    width = np.mean((hi[ok] - lo[ok]) / price[ok]) * 100          # 범위 폭 (오늘 가격 대비 %)
    return inside.mean() * 100, width


def save_model(model, path):
    """Windows에서 LightGBM이 한글 경로에 직접 못 쓰는 문제 → 파이썬으로 저장."""
    with open(path, "w", encoding="utf-8") as fw:
        fw.write(model.booster_.model_to_string(num_iteration=model.best_iteration_))


def fit(lgb, X, y, Xv, yv, params, alpha=None):
    p = dict(params)
    if alpha is not None:
        p.update(objective="quantile", alpha=alpha)
    model = lgb.LGBMRegressor(**p)
    model.fit(X, y, eval_set=[(Xv, yv)], eval_metric="quantile" if alpha is not None else "l1",
              callbacks=[lgb.early_stopping(100, verbose=False)])
    return model


def main():
    import lightgbm as lgb
    warnings.filterwarnings("ignore", message=".*eval_set.*deprecated.*")
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default="wholesale", help="학습 표 이름 (data/train_<target>.csv.gz)")
    ap.add_argument("--h", default=",".join(map(str, ALL_H)), help="예측 기간(일), 쉼표로 구분")
    ap.add_argument("--bands", default="80,90", help="범위 (80 / 90 / 80,90)")
    ap.add_argument("--fast", action="store_true", help="빠른 시험 실행 (나무 300개, 학습률 0.1)")
    ap.add_argument("--items", default="배추,무,양파,파,깐마늘(국산),시금치,상추,오이,사과,감자")
    ap.add_argument("--plot", default="배추,양파,사과")
    a = ap.parse_args()
    horizons = [int(x) for x in a.h.split(",") if x.strip()]
    bands = [int(b) for b in a.bands.split(",") if b.strip()]
    out = HERE / f"results_{a.target}"
    (out / "models").mkdir(parents=True, exist_ok=True)
    params = dict(n_estimators=3000, learning_rate=0.03, num_leaves=63, min_child_samples=50, subsample=0.8,
                  subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0, verbose=-1)
    if a.fast:
        params.update(n_estimators=300, learning_rate=0.1)

    print("데이터 읽는 중…")
    t = pd.read_csv(DATA / f"train_{a.target}.csv.gz", parse_dates=["date"], low_memory=False)
    t = t[t["price"] > 0].reset_index(drop=True).copy()
    t["sid_cat"] = t["sid"].astype("category")
    t["cat_cat"] = t["category"].astype("category")
    feats = [c for c in t.columns if c not in DROP and not (c.startswith("y") and c[1:].isdigit())]
    first = t.groupby("sid")["date"].min()
    has_train = (first <= TRAIN_END)
    print(f"  {len(t):,}행 · 시계열 {t['sid'].nunique()}개 (학습 기간 자료 없는 시계열 {int((~has_train).sum())}개) · 특징 {len(feats)}개")
    print(f"  예측 기간 {horizons}일 · 범위 {bands}% · " + ("빠른 실행" if a.fast else "본 실행"))

    metric_rows, item_rows, preds, score_rows, calib = [], [], [], [], []
    t0 = time.time()
    for h in horizons:
        y = t[f"y{h}"]
        tgt_date = t["date"] + pd.Timedelta(days=h)
        has = y.notna() & (y > 0)
        tr = has & (tgt_date <= TRAIN_END)
        va = has & (t["date"] > TRAIN_END) & (tgt_date <= VALID_END)
        te = has & (t["date"] > VALID_END)
        with np.errstate(divide="ignore", invalid="ignore"):
            target = np.log(y / t["price"])
        print(f"\n[{h}일 뒤] 학습 {tr.sum():,} · 검증 {va.sum():,} · 시험 {te.sum():,}행")
        X, Xv = t.loc[tr, feats], t.loc[va, feats]

        # 가운데 값
        m_mid = fit(lgb, X, target[tr], Xv, target[va], params)
        save_model(m_mid, out / "models" / f"{a.target}_h{h}_mid.txt")
        mid = pd.Series(m_mid.predict(t[feats], num_iteration=m_mid.best_iteration_), index=t.index)
        print(f"    가운데 값: 나무 {m_mid.best_iteration_}개")
        imp = pd.Series(m_mid.booster_.feature_importance("gain"), index=feats)
        (imp / imp.sum()).round(4).sort_values(ascending=False).rename("gain_share").to_csv(
            out / f"feature_importance_h{h}.csv", encoding="utf-8-sig")

        # 범위 (분위 회귀) + 보정
        cand = {"① 오늘 가격 그대로": t["price"], "② 작년 같은 시기 흐름": seasonal_baseline(t, h),
                "LightGBM": t["price"] * np.exp(mid)}
        rng = {}
        for b in bands:
            lo_a, hi_a = BANDS[b]
            qs = {}
            for al in (lo_a, hi_a):
                m_q = fit(lgb, X, target[tr], Xv, target[va], params, alpha=al)
                save_model(m_q, out / "models" / f"{a.target}_h{h}_q{int(round(al * 100)):02d}.txt")
                qs[al] = pd.Series(m_q.predict(t[feats], num_iteration=m_q.best_iteration_), index=t.index)
            lo = np.minimum(qs[lo_a], mid)                 # 아래 ≤ 가운데 ≤ 위 가 되도록
            hi = np.maximum(qs[hi_a], mid)
            # CQR 보정: 검증 기간에서 범위 밖으로 벗어난 정도의 분위수만큼 넓히거나 좁힘
            e = np.maximum(lo[va] - target[va], target[va] - hi[va]).dropna().to_numpy()
            n = len(e)
            level = min(1.0, np.ceil((n + 1) * b / 100) / n)
            q = float(np.quantile(e, level))
            calib.append({"h": h, "band": b, "q_log": round(q, 6), "n_valid": n})
            rng[b] = {"raw": (lo, hi), "cal": (lo - q, hi + q)}
            print(f"    {b}% 범위: 보정값 {q:+.4f} (log)")

        # 90% 범위는 항상 80% 범위를 감싸도록 (넓은 범위가 좁은 범위보다 안쪽에 오지 않게)
        if 80 in rng and 90 in rng:
            for kind in ("raw", "cal"):
                lo8, hi8 = rng[80][kind]
                lo9, hi9 = rng[90][kind]
                rng[90][kind] = (np.minimum(lo9, lo8), np.maximum(hi9, hi8))

        # 성적
        for split, mask in (("검증 2024", va), ("시험 2025~", te)):
            for grp in ["전체"] + sorted(t["category"].unique()):
                gm = mask if grp == "전체" else (mask & (t["category"] == grp))
                yy, pp = y[gm].to_numpy(), t.loc[gm, "price"].to_numpy()
                row_base = {"h": h, "기간": split, "부류": grp}
                for name, p in cand.items():
                    mape, dirc, nn = scores(yy, p[gm].to_numpy(), pp)
                    r = {**row_base, "모델": name, "MAPE(%)": round(mape, 2), "방향적중(%)": round(dirc, 1), "행": nn}
                    if name == "LightGBM":
                        for b in bands:
                            for kind in ("raw", "cal"):
                                lo, hi = rng[b][kind]
                                cov, wid = coverage(yy, (pp * np.exp(lo[gm])), (pp * np.exp(hi[gm])), pp)
                                tag = "보정후" if kind == "cal" else "보정전"
                                r[f"{b}%적중_{tag}"] = round(cov, 1)
                                r[f"{b}%폭_{tag}"] = round(wid, 1)
                    metric_rows.append(r)
        r_te = [r for r in metric_rows if r["h"] == h and r["기간"].startswith("시험") and r["부류"] == "전체"]
        msg = " · ".join(f"{r['모델'][:2] if not r['모델'].startswith('L') else 'LGBM'} {r['MAPE(%)']}%" for r in r_te)
        cov_msg = " · ".join(f"{b}% 적중 {r_te[-1].get(f'{b}%적중_보정후')}%" for b in bands)
        print(f"  시험 MAPE: {msg} | {cov_msg}  (누적 {time.time() - t0:,.0f}초)")

        # 시계열별
        price = t["price"]
        tt = t[te]
        for (sid, cat), g in tt.groupby(["sid", "category"]):
            idx = g.index
            yy, pp = y[idx].to_numpy(), price[idx].to_numpy()
            row = {"h": h, "series_id": int(g["series_id"].iat[0]), "sid": sid, "category": cat,
                   "price_unit": g["price_unit"].iat[0], "has_train": bool(has_train.get(sid, False)), "행": len(idx)}
            for name, p in cand.items():
                row[f"MAPE_{name}"] = round(scores(yy, p[idx].to_numpy(), pp)[0], 2)
            mape, dirc, nn = scores(yy, cand["LightGBM"][idx].to_numpy(), pp)
            sc = {"series_id": row["series_id"], "horizon_days": h, "model": "LightGBM v0.4", "period": "시험 2025~",
                  "mape": round(mape, 2), "direction_hit": round(dirc, 1), "n": nn}
            for b in bands:
                lo, hi = rng[b]["cal"]
                cov, _ = coverage(yy, pp * np.exp(lo[idx]), pp * np.exp(hi[idx]), pp)
                row[f"{b}%적중"] = round(cov, 1)
                sc[f"coverage{b}"] = round(cov, 1)
            item_rows.append(row)
            score_rows.append(sc)

        pr = tt[["series_id", "date", "sid", "category", "price_unit", "price"]].assign(h=h, actual=y[te])
        pr["target_date"] = pr["date"] + pd.Timedelta(days=h)
        pr["pred"] = cand["LightGBM"][te]
        for b in bands:
            lo, hi = rng[b]["cal"]
            pr[f"low{b}"] = price[te] * np.exp(lo[te])
            pr[f"high{b}"] = price[te] * np.exp(hi[te])
        pr["naive"] = cand["① 오늘 가격 그대로"][te]
        pr["season"] = cand["② 작년 같은 시기 흐름"][te]
        preds.append(pr)

    # 저장
    m = pd.DataFrame(metric_rows)
    m.to_csv(out / "metrics.csv", index=False, encoding="utf-8-sig")
    te_m = m[m["기간"].str.startswith("시험")]
    summ = te_m.pivot_table(index=["h", "부류"], columns="모델", values="MAPE(%)", sort=False)
    extra = te_m[te_m["모델"] == "LightGBM"].set_index(["h", "부류"])
    keep = ["방향적중(%)"] + [c for c in extra.columns if "적중_" in c or "폭_" in c]
    summ = summ.join(extra[keep])
    summ.to_csv(out / "summary_test.csv", encoding="utf-8-sig")
    im = pd.DataFrame(item_rows)
    im.to_csv(out / "metrics_by_item.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(calib).to_csv(out / "calibration.csv", index=False, encoding="utf-8-sig")
    pr = pd.concat(preds)
    num = pr.select_dtypes("float").columns
    pr[num] = pr[num].round(1)
    pr.to_csv(out / "predictions_test.csv", index=False, encoding="utf-8-sig")
    db = pr.rename(columns={"date": "base_date", "h": "horizon_days", "pred": "pred_price", "actual": "actual_price",
                            **{f"low{b}": f"pred_low{b}" for b in bands}, **{f"high{b}": f"pred_high{b}" for b in bands}})
    db["model"] = "LightGBM v0.4"
    for c in ("base_date", "target_date"):
        db[c] = db[c].dt.strftime("%Y-%m-%d")
    cols = ["series_id", "base_date", "horizon_days", "target_date", "model", "pred_price"] + \
           [f"pred_{k}{b}" for b in bands for k in ("low", "high")] + ["actual_price", "price_unit"]
    db[cols].to_csv(out / "prediction_db.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(score_rows).to_csv(out / "model_score_db.csv", index=False, encoding="utf-8-sig")

    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 30)
    print("\n[시험 기간(2025~) 전체 성적] MAPE 낮을수록 좋음 · 적중률은 범위 목표(80/90%)에 가까울수록 좋음")
    show = summ.xs("전체", level="부류")
    print(show.round(1).to_string())
    print("\n[부류별 MAPE, 7일 뒤]" if 7 in horizons else "")
    if 7 in horizons:
        print(summ.loc[7].iloc[:, :3].round(2).to_string())
    keys = [k.strip() for k in a.items.split(",") if k.strip()]
    h_show = 7 if 7 in horizons else horizons[0]
    sel = im[(im["h"] == h_show) & im["sid"].str.split("|").str[0].isin(keys)]
    mcols = [c for c in im.columns if c.startswith("MAPE_")] + [c for c in im.columns if c.endswith("%적중")]
    print(f"\n[주요 품목, {h_show}일 뒤]")
    print(sel[["sid"] + mcols].to_string(index=False))
    n_new = int((~im.drop_duplicates("sid")["has_train"]).sum()) if len(im) else 0
    if n_new:
        print(f"\n※ 학습 기간 자료가 없는 시계열 {n_new}개는 metrics_by_item.csv 에서 has_train=False 로 표시")

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
        for name in ["Malgun Gothic", "AppleGothic", "NanumGothic", "Noto Sans CJK KR", "Noto Sans CJK JP"]:
            if any(name == f.name for f in font_manager.fontManager.ttflist):
                plt.rcParams["font.family"] = name
                break
        plt.rcParams["axes.unicode_minus"] = False
        b0 = bands[0]
        for item in [k.strip() for k in a.plot.split(",") if k.strip()]:
            g = pr[(pr["h"] == h_show) & (pr["sid"].str.split("|").str[0] == item)]
            if g.empty:
                continue
            sid = g["sid"].value_counts().index[0]
            g = g[g["sid"] == sid].sort_values("target_date")
            fig, ax = plt.subplots(figsize=(12, 4.2), dpi=120)
            ax.fill_between(g["target_date"], g[f"low{b0}"], g[f"high{b0}"], color="#DDEB8F", alpha=0.7, lw=0, label=f"{b0}% 범위")
            ax.plot(g["target_date"], g["actual"], color="#222222", lw=1.5, label=f"실제 ({h_show}일 뒤)")
            ax.plot(g["target_date"], g["pred"], color="#1F5135", lw=1.1, ls="--", label="예측 (점선)")
            ax.set_title(f"{sid} · 도매가 {g['price_unit'].iat[0]} · 시험 기간 {h_show}일 뒤 예측")
            ax.grid(alpha=0.25); ax.legend(frameon=False, loc="upper left", fontsize=8)
            for s in ("top", "right"):
                ax.spines[s].set_visible(False)
            fig.tight_layout()
            fig.savefig(out / f"plot_{item}.png")
            plt.close(fig)
    except Exception as e:
        print("그래프 생략:", e)
    print(f"\n결과 저장: {out}  (총 {time.time() - t0:,.0f}초)")


if __name__ == "__main__":
    main()
