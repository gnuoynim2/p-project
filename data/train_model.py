"""
예측 모델 (version_8): 농산물 도매가 · 1~7·14·21·28일 뒤 · 예측값(점선) + 범위(80%·90%)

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
                   version_3: 손실 함수 L1 (절대 오차) — 평가 지표 MAPE와 같은 성격, 급등 이상값에 덜 끌려감
  특징             version_4: 단기 신호 7개 추가 (ret1, ret3, ma7_gap, vol7, q3_gap, kprice3_gap28, kprice3_ret3)
                   → build_dataset.py (version_4) 로 학습 표를 다시 만들어야 함
  기준선 대체      version_5: 검증 기간(2024)에 '① 오늘 가격 그대로'가 모델보다 나았던 (시계열, 기간)은
                   점선을 오늘 가격으로 대신함 (범위는 그대로 모델 범위). 고른 목록 → fallback.csv
                   공정한 확인: 2024 상반기로 고르고 하반기로 채점한 결과를 '검증 하반기(상반기로 고름)' 행에 따로 적음
                   (2024 전체로 고르면 2024 성적은 고른 데이터로 채점하는 셈이라 좋게 나옴)
  대체 규칙        version_6: 2024 상반기와 하반기 '둘 다'에서 기준선①이 나은 곳만 대체 (해마다 뒤집히는 곳 제외)
                   공정한 확인: 1분기·2분기 둘 다 기준선이 나은 곳을 고르고 하반기로 채점
                   비교용으로 version_5 규칙(2024 전체 한 번 비교) 결과도 'LightGBM v5규칙' 으로 함께 적음
                   (version_5·6 은 채택 안 함 → version_7 은 FALLBACK = False)
  편향 보정        version_7: 기간(h)마다 점선을 일정 비율만큼 내리거나 올림. 그 비율은 검증 기간(2024)에서
                   MAPE가 가장 작아지는 값 (−5% ~ +5%, 0.1% 단위). 범위 모델은 그대로
                   공정한 확인: 2024 상반기로 비율을 정하고 하반기로 채점 → '검증 하반기(상반기로 고름)' 행
  범위 보정 부류별  version_8: CQR 보정값을 부류(채소·과일·식량·특용)마다 따로 정함 (점선은 그대로)
                   성적표: '…적중_보정후'·'…폭_보정후' = 부류별 보정(v8), '…적중_전체보정'·'…폭_전체보정' = 한 번에 보정(v7)
                   공정한 확인: 상반기로 보정값을 정하고 하반기 적중률로 채점
  범위 아래·위     LightGBM 분위 회귀: 80% 범위 = 10%·90% 지점, 90% 범위 = 5%·95% 지점
  범위 보정        검증 기간(2024)에 실제 가격이 범위에 들어간 비율을 보고 범위 폭을 맞춤 (CQR 방식)
                   → '보정 전'과 '보정 후' 적중률을 둘 다 성적표에 적음
기준선  ① 오늘 가격 그대로   ② 작년 같은 시기 흐름

결과 (results_wholesale_<VERSION>/, 예: results_wholesale_version_2/)
  summary_test.csv          ★ 시험 기간 요약: 기간(h) × 부류 · MAPE(기준선①②, 모델), 방향 적중, 범위 적중률·폭
  metrics.csv               검증·시험 기간 전체 성적
  metrics_by_item.csv       시계열별 성적 (has_train=False: 2024년 이후 생겨 학습 자료가 없는 시계열)
  predictions_test.csv      시험 기간 예측값 (예측·범위·기준선·실제)
  prediction_db.csv         ★ DB prediction 테이블 형식 (pred_low80/high80/low90/high90 포함)
  model_score_db.csv        ★ DB model_score 테이블 형식
  calibration.csv           범위 보정값 (매일 예측할 때 같은 값을 씀). version_8: 부류별 값, used=True 인 줄을 사용
  feature_importance_h*.csv 기간별 중요한 특징
  fallback.csv              (시계열, 기간)별 상반기·하반기 검증 MAPE(모델 / 기준선①)와 대체 여부 (v6 규칙, v5 규칙)
  predictions_valid.csv     version_6: 검증 기간(2024) '모델만' 예측값 → 다른 대체 규칙을 다시 학습하지 않고 시험해 볼 수 있음
  bias.csv                  version_7: 기간별 편향 보정 비율 (2024 전체 / 상반기) — 매일 예측할 때 같은 값을 씀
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
VERSION = "version_8"                 # 결과·DB에 남는 모델 이름 (다음 실험 땐 version_9 등으로 바꾸기)
CALIB_BY = "category"                 # version_8: 범위 보정을 부류별로. "all" = version_7 (전체 한 번)
CALIB_MIN_ROWS = 200                  # 부류의 검증 행이 이보다 적으면 전체 보정값을 씀
BIAS_FIX = True                       # version_7: 기간별 편향 보정. False 면 version_4 와 같음
BIAS_GRID = np.round(np.arange(-0.05, 0.0501, 0.001), 3)   # 시험해 볼 보정값 (log, 약 −5% ~ +5%)
FALLBACK = False                      # 검증에서 기준선①이 더 나은 (시계열, 기간)은 점선을 오늘 가격으로. False = version_4
FALLBACK_RULE = "both"                # version_6: "both" = 상반기·하반기 둘 다 기준선이 나아야 대체 / "all" = version_5 (2024 전체 한 번 비교)
FALLBACK_MIN_ROWS = 20                # 판단에 쓰는 기간의 검증 행이 이보다 적으면 판단하지 않음 (모델 그대로). "both"는 반기마다 절반(10)
Q1_END = pd.Timestamp("2024-03-31")   # 공정한 확인용 ("both"): 1분기·2분기 둘 다로 고르고 하반기로 채점
FALLBACK_MARGIN = 0.0                 # 기준선 MAPE가 모델보다 이만큼(%p) 이상 낮아야 대체
H1_END = pd.Timestamp("2024-06-30")   # 공정한 확인용: 상반기로 고르고 하반기로 채점
USE_SHORT = True                      # version_4: 단기 신호 특징 사용. False 면 version_3 과 같은 특징 46개
SHORT_FEATS = {"ret1", "ret3", "ma7_gap", "vol7", "q3_gap", "kprice3_gap28", "kprice3_ret3"}
MID_OBJECTIVE = "regression_l1"       # version_3: 가운데 값(점선) 손실 함수. version_1·2 는 "regression"(L2, 오차 제곱 평균)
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


def pick_fallback(sids, y, price, mid, mask, min_rows=None):
    """mask 행에서 시계열별 MAPE(모델 vs 기준선①)를 비교해 기준선이 나은 시계열 표를 돌려줌."""
    min_rows = FALLBACK_MIN_ROWS if min_rows is None else min_rows
    yy = y[mask]
    d = pd.DataFrame({"sid": sids[mask],
                      "m": (np.abs(price[mask] * np.exp(mid[mask]) - yy) / yy).to_numpy(),
                      "b": (np.abs(price[mask] - yy) / yy).to_numpy()})
    g = d.groupby("sid").agg(n_valid=("m", "size"), mape_model=("m", "mean"), mape_naive=("b", "mean"))
    g[["mape_model", "mape_naive"]] *= 100
    g["use_naive"] = (g["n_valid"] >= min_rows) & (g["mape_naive"] < g["mape_model"] - FALLBACK_MARGIN)
    return g


def pick_both(sids, y, price, mid, mask_a, mask_b):
    """version_6: 두 기간 각각에서 기준선이 나은 시계열만 대체. 기간마다 행 수 기준은 절반."""
    half = FALLBACK_MIN_ROWS // 2
    ga = pick_fallback(sids, y, price, mid, mask_a, half)
    gb = pick_fallback(sids, y, price, mid, mask_b, half)
    g = ga.add_suffix("_a").join(gb.add_suffix("_b"), how="outer")
    g["use_naive"] = g["use_naive_a"].fillna(False).astype(bool) & g["use_naive_b"].fillna(False).astype(bool)
    return g


def best_shift(y, price, mid, mask):
    """mask 행에서 점선에 더했을 때 MAPE가 가장 작아지는 값(log)을 고름."""
    yy, pp, mm = y[mask].to_numpy(), price[mask].to_numpy(), mid[mask].to_numpy()
    ok = np.isfinite(yy) & np.isfinite(mm) & (yy > 0)
    yy, pp, mm = yy[ok], pp[ok], mm[ok]
    errs = [np.mean(np.abs(pp * np.exp(mm + c) - yy) / yy) * 100 for c in BIAS_GRID]
    i = int(np.argmin(errs))
    i0 = int(np.argmin(np.abs(BIAS_GRID)))
    return float(BIAS_GRID[i]), errs[i0], errs[i], int(ok.sum())


def cqr_q(lo, hi, target, mask, b):
    """CQR 보정값: mask 행에서 범위 밖으로 벗어난 정도의 b% 분위수. (값, 행 수)"""
    e = np.maximum(lo[mask] - target[mask], target[mask] - hi[mask]).dropna().to_numpy()
    n = len(e)
    if n == 0:
        return np.nan, 0
    level = min(1.0, np.ceil((n + 1) * b / 100) / n)
    return float(np.quantile(e, level)), n


def save_model(model, path):
    """Windows에서 LightGBM이 한글 경로에 직접 못 쓰는 문제 → 파이썬으로 저장."""
    with open(path, "w", encoding="utf-8") as fw:
        fw.write(model.booster_.model_to_string(num_iteration=model.best_iteration_))


def fit(lgb, X, y, Xv, yv, params, alpha=None):
    p = dict(params)
    if alpha is not None:
        p.update(objective="quantile", alpha=alpha)
    else:
        p.update(objective=MID_OBJECTIVE)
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
    out = HERE / f"results_{a.target}_{VERSION}"          # 버전마다 다른 폴더 → 이전 버전 결과를 덮어쓰지 않음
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
    if not USE_SHORT:
        feats = [c for c in feats if c not in SHORT_FEATS]
    elif not SHORT_FEATS <= set(feats):
        raise SystemExit(f"학습 표에 단기 신호 특징이 없습니다: {sorted(SHORT_FEATS - set(feats))}\n"
                         "→ version_4 build_dataset.py 로 학습 표를 다시 만드세요:  python build_dataset.py")
    first = t.groupby("sid")["date"].min()
    has_train = (first <= TRAIN_END)
    print(f"  {len(t):,}행 · 시계열 {t['sid'].nunique()}개 (학습 기간 자료 없는 시계열 {int((~has_train).sum())}개) · 특징 {len(feats)}개")
    print(f"  예측 기간 {horizons}일 · 범위 {bands}% · " + ("빠른 실행" if a.fast else "본 실행"))

    metric_rows, item_rows, preds, score_rows, calib, fb_rows, vpreds, bias_rows = [], [], [], [], [], [], [], []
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
        mid_model = mid.copy()                              # 모델만의 점선 (비교용)
        mid_h1 = mid.copy()
        mid_v5, mid_v5h1 = mid.copy(), mid.copy()
        vpreds.append(t.loc[va, ["series_id", "date", "sid", "category", "price"]].assign(
            h=h, actual=y[va], pred_model=(t["price"] * np.exp(mid_model))[va]))
        if BIAS_FIX:
            # version_7: 기간별 편향 보정 — 2024 전체로 정한 값은 시험·DB에, 상반기로 정한 값은 하반기 확인에만
            c_all, e0_all, e1_all, n_all = best_shift(y, t["price"], mid, va)
            c_h1, e0_h1, e1_h1, n_h1 = best_shift(y, t["price"], mid, va & (tgt_date <= H1_END))
            mid = mid + c_all
            mid_h1 = mid_h1 + c_h1
            bias_rows.append({"h": h, "shift_log": c_all, "shift_pct": round((np.exp(c_all) - 1) * 100, 2),
                              "valid_mape_before": round(e0_all, 3), "valid_mape_after": round(e1_all, 3), "n_valid": n_all,
                              "shift_log_h1": c_h1, "h1_mape_before": round(e0_h1, 3), "h1_mape_after": round(e1_h1, 3), "n_h1": n_h1})
            print(f"    편향 보정: 점선 {(np.exp(c_all) - 1) * 100:+.1f}% (2024 MAPE {e0_all:.2f} → {e1_all:.2f}) · 상반기로 정하면 {(np.exp(c_h1) - 1) * 100:+.1f}%")
        if FALLBACK:
            sid_s, price_s = t["sid"], t["price"]
            va_a = va & (tgt_date <= H1_END)                         # 2024 상반기 (정답 날짜까지 상반기 안)
            va_b = va & (t["date"] > H1_END)                         # 2024 하반기
            q1 = va & (tgt_date <= Q1_END)                           # 1분기
            q2 = va & (t["date"] > Q1_END) & (tgt_date <= H1_END)    # 2분기
            # version_5 규칙 (비교용): 2024 전체 한 번 비교 / 공정한 확인은 상반기로 고름
            g5 = pick_fallback(sid_s, y, price_s, mid, va)
            g5h1 = pick_fallback(sid_s, y, price_s, mid, va_a)
            mid_v5[sid_s.isin(g5.index[g5["use_naive"]])] = 0.0
            mid_v5h1[sid_s.isin(g5h1.index[g5h1["use_naive"]])] = 0.0
            # version_6 규칙: 상반기·하반기 둘 다 / 공정한 확인은 1분기·2분기 둘 다로 고름
            g6 = pick_both(sid_s, y, price_s, mid, va_a, va_b)
            g6h1 = pick_both(sid_s, y, price_s, mid, q1, q2)
            if FALLBACK_RULE == "both":
                use, use_h1 = g6.index[g6["use_naive"]], g6h1.index[g6h1["use_naive"]]
            else:
                use, use_h1 = g5.index[g5["use_naive"]], g5h1.index[g5h1["use_naive"]]
            mid_h1[sid_s.isin(use_h1)] = 0.0
            mid[sid_s.isin(use)] = 0.0                      # log(오늘 가격 / 오늘 가격) = 0 → 점선 = 오늘 가격
            fbt = g6[["n_valid_a", "mape_model_a", "mape_naive_a", "n_valid_b", "mape_model_b", "mape_naive_b"]].copy()
            fbt["use_naive"] = fbt.index.isin(use)
            fbt["use_naive_v5"] = fbt.index.isin(g5.index[g5["use_naive"]])
            fbt["use_naive_check"] = fbt.index.isin(use_h1)
            fb_rows.append(fbt.rename_axis("sid").reset_index().assign(h=h))
            print(f"    기준선 대체: {len(use)}개 시계열 (규칙 {FALLBACK_RULE} · version_5 규칙이면 {int(g5['use_naive'].sum())}개)")
        imp = pd.Series(m_mid.booster_.feature_importance("gain"), index=feats)
        (imp / imp.sum()).round(4).sort_values(ascending=False).rename("gain_share").to_csv(
            out / f"feature_importance_h{h}.csv", encoding="utf-8-sig")

        # 범위 (분위 회귀) + 보정
        cand = {"① 오늘 가격 그대로": t["price"], "② 작년 같은 시기 흐름": seasonal_baseline(t, h),
                "LightGBM": t["price"] * np.exp(mid)}
        if FALLBACK or BIAS_FIX:
            cand["LightGBM 모델만"] = t["price"] * np.exp(mid_model)
        if FALLBACK:
            if FALLBACK_RULE == "both":
                cand["LightGBM v5규칙"] = t["price"] * np.exp(mid_v5)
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
            # version_8: 전체 한 번(v7) + 부류별(v8) 둘 다 계산. 2024 전체 → 시험·DB, 상반기 → 하반기 확인
            cat_s = t["category"]
            va_h1 = va & (tgt_date <= H1_END)
            qv = {}
            for tag_m, mk in (("full", va), ("h1", va_h1)):
                q_all, n_all = cqr_q(lo, hi, target, mk, b)
                qcat = {}
                for c in sorted(cat_s.unique()):
                    qc, nc = cqr_q(lo, hi, target, mk & (cat_s == c), b)
                    qcat[c] = (qc if nc >= CALIB_MIN_ROWS and np.isfinite(qc) else q_all, nc)
                qv[tag_m] = (q_all, n_all, qcat)
                if tag_m == "full":
                    calib.append({"h": h, "band": b, "category": "전체", "q_log": round(q_all, 6), "n_valid": n_all,
                                  "used": CALIB_BY != "category"})
                    for c, (qc, nc) in qcat.items():
                        calib.append({"h": h, "band": b, "category": c, "q_log": round(qc, 6), "n_valid": nc,
                                      "used": CALIB_BY == "category"})
            def shifted(kind_key, by_cat):
                q_all, _, qcat = qv[kind_key]
                qq = cat_s.map({c: v[0] for c, v in qcat.items()}).astype(float) if by_cat else pd.Series(q_all, index=t.index)
                # 2026-12-09 수정: 보정값이 음수(범위를 좁힘)면 하한이 점선 위로, 상한이 점선 아래로 넘어갈 수 있음
                # → 보정한 뒤에 다시 '하한 ≤ 점선 ≤ 상한'을 맞춤 (전에는 보정 전에만 맞춰서 1·2일 예측 일부가 뒤집힘)
                return (np.minimum(lo - qq, mid), np.maximum(hi + qq, mid))
            by_cat = CALIB_BY == "category"
            rng[b] = {"raw": (lo, hi), "cal": shifted("full", by_cat), "cal_all": shifted("full", False),
                      "cal_h1": shifted("h1", by_cat), "cal_all_h1": shifted("h1", False)}
            q_all = qv["full"][0]
            print(f"    {b}% 범위: 보정값 전체 {q_all:+.4f} · 부류별 " +
                  " ".join(f"{c} {v[0]:+.4f}" for c, v in qv["full"][2].items()) + " (log)")

        # 90% 범위는 항상 80% 범위를 감싸도록 (넓은 범위가 좁은 범위보다 안쪽에 오지 않게)
        if 80 in rng and 90 in rng:
            for kind in rng[80]:
                lo8, hi8 = rng[80][kind]
                lo9, hi9 = rng[90][kind]
                rng[90][kind] = (np.minimum(lo9, lo8), np.maximum(hi9, hi8))

        # 성적
        splits = [("검증 2024", va, cand), ("시험 2025~", te, cand)]
        if FALLBACK or BIAS_FIX or CALIB_BY == "category":
            va2 = va & (t["date"] > H1_END)
            cand_h1 = {"① 오늘 가격 그대로": cand["① 오늘 가격 그대로"], "LightGBM 모델만": cand["LightGBM 모델만"],
                       "LightGBM": t["price"] * np.exp(mid_h1)}
            if FALLBACK and FALLBACK_RULE == "both":
                cand_h1["LightGBM v5규칙"] = t["price"] * np.exp(mid_v5h1)
            splits.append(("검증 하반기(상반기로 고름)", va2, cand_h1))
        for split, mask, cands in splits:
            for grp in ["전체"] + sorted(t["category"].unique()):
                gm = mask if grp == "전체" else (mask & (t["category"] == grp))
                yy, pp = y[gm].to_numpy(), t.loc[gm, "price"].to_numpy()
                row_base = {"h": h, "기간": split, "부류": grp}
                for name, p in cands.items():
                    mape, dirc, nn = scores(yy, p[gm].to_numpy(), pp)
                    r = {**row_base, "모델": name, "MAPE(%)": round(mape, 2), "방향적중(%)": round(dirc, 1), "행": nn}
                    if name == "LightGBM":
                        fair = split.startswith("검증 하반기")
                        kinds = ((("cal_h1", "보정후"), ("cal_all_h1", "전체보정")) if fair else
                                 (("raw", "보정전"), ("cal", "보정후"), ("cal_all", "전체보정")))
                        for b in bands:
                            for kind, tag in kinds:
                                lo, hi = rng[b][kind]
                                cov, wid = coverage(yy, (pp * np.exp(lo[gm])), (pp * np.exp(hi[gm])), pp)
                                r[f"{b}%적중_{tag}"] = round(cov, 1)
                                r[f"{b}%폭_{tag}"] = round(wid, 1)
                    metric_rows.append(r)
        r_te = [r for r in metric_rows if r["h"] == h and r["기간"].startswith("시험") and r["부류"] == "전체"]
        short = {"LightGBM": "LGBM", "LightGBM 모델만": "모델만", "LightGBM v5규칙": "v5규칙"}
        msg = " · ".join(f"{short.get(r['모델'], r['모델'][:2])} {r['MAPE(%)']}%" for r in r_te)
        r_lg = next(r for r in r_te if r["모델"] == "LightGBM")
        cov_msg = " · ".join(f"{b}% 적중 {r_lg.get(f'{b}%적중_보정후')}%" for b in bands)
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
            sc = {"series_id": row["series_id"], "horizon_days": h, "model": f"LightGBM {VERSION}", "period": "시험 2025~",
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
    if fb_rows:
        fb = pd.concat(fb_rows, ignore_index=True)
        fb = fb[["h", "sid"] + [c for c in fb.columns if c not in ("h", "sid")]]
        mc = [c for c in fb.columns if c.startswith("mape_")]
        fb[mc] = fb[mc].round(3)
        fb.to_csv(out / "fallback.csv", index=False, encoding="utf-8-sig")
        print("\n[기준선 대체 (시계열 수)] " + " · ".join(f"{h}일 {int(n)}" for h, n in fb.groupby("h")["use_naive"].sum().items()))
        print("[version_5 규칙이었다면] " + " · ".join(f"{h}일 {int(n)}" for h, n in fb.groupby("h")["use_naive_v5"].sum().items()))
        chk = m[(m["기간"].str.startswith("검증 하반기")) & (m["부류"] == "전체")].pivot_table(index="h", columns="모델", values="MAPE(%)", sort=False)
        print("[공정한 확인: 2024 상반기 자료로 고르고 하반기로 채점, MAPE] LightGBM = 대체 적용 (v6: 1·2분기 둘 다)")
        print(chk.round(2).to_string())
    if bias_rows:
        bz = pd.DataFrame(bias_rows)
        bz.to_csv(out / "bias.csv", index=False, encoding="utf-8-sig")
        print("\n[편향 보정 비율 (2024 전체로 정함)] " + " · ".join(f"{r.h}일 {r.shift_pct:+.1f}%" for r in bz.itertuples()))
        chk = m[(m["기간"].str.startswith("검증 하반기")) & (m["부류"] == "전체")].pivot_table(index="h", columns="모델", values="MAPE(%)", sort=False)
        print("[공정한 확인: 2024 상반기로 보정값을 정하고 하반기로 채점, MAPE] LightGBM = 보정 적용")
        print(chk.round(2).to_string())
    if CALIB_BY == "category" and 80 in bands:
        cc = m[(m["모델"] == "LightGBM") & (m["부류"] != "전체") & m["기간"].isin(["검증 하반기(상반기로 고름)", "시험 2025~"])]
        cc = cc[cc["h"].isin([1, 7, 28])][["기간", "h", "부류", "80%적중_전체보정", "80%적중_보정후", "80%폭_전체보정", "80%폭_보정후"]]
        print("\n[부류별 80% 범위 적중률·폭: 전체보정(v7) → 부류별 보정(v8)]")
        print(cc.to_string(index=False))
    vp = pd.concat(vpreds)
    vp[["price", "actual", "pred_model"]] = vp[["price", "actual", "pred_model"]].round(1)
    vp.to_csv(out / "predictions_valid.csv", index=False, encoding="utf-8-sig")
    pr = pd.concat(preds)
    # 범위 검사: 하한 ≤ 점선 ≤ 상한, 90% 범위 ⊇ 80% 범위 (어기면 저장하지 않고 멈춤)
    chk = pr.dropna(subset=["pred"])
    bad = (chk["low80"] > chk["pred"]) | (chk["pred"] > chk["high80"])
    if {"low90", "high90"} <= set(chk.columns):
        bad |= (chk["low90"] > chk["low80"]) | (chk["high80"] > chk["high90"])
    if bad.any():
        raise SystemExit(f"범위 오류 {int(bad.sum())}행: 하한 ≤ 점선 ≤ 상한이 아닌 예측이 있습니다. 저장하지 않습니다.")
    print("범위 검사 통과: 모든 예측에서 하한 ≤ 점선 ≤ 상한, 90% 범위가 80% 범위를 감쌈")
    num = pr.select_dtypes("float").columns
    pr[num] = pr[num].round(1)
    pr.to_csv(out / "predictions_test.csv", index=False, encoding="utf-8-sig")
    db = pr.rename(columns={"date": "base_date", "h": "horizon_days", "pred": "pred_price", "actual": "actual_price",
                            **{f"low{b}": f"pred_low{b}" for b in bands}, **{f"high{b}": f"pred_high{b}" for b in bands}})
    db["model"] = f"LightGBM {VERSION}"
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
