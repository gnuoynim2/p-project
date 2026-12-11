"""
매일 예측: 기준일까지의 자료로 1·2·…·7·14·21·28일 뒤 도매가 예측 (LIVE)

  python predict_today.py                         # data/clean 파일에서 읽고, 자료의 마지막 날 기준
  python predict_today.py --source db             # DB 에서 읽기 (.env 의 DB_HOST 등)
  python predict_today.py --date 2026-11-20       # 기준일 지정 (그날 이후 자료는 쓰지 않음)
  python predict_today.py --date 2026-11-20 --compare results_wholesale_version_8/prediction_db.csv
                                                  # 과거 날짜로 돌려 백테스트 예측과 같은지 검사

필요: model_package_<버전>/ (make_model_package.py 로 만듦)
결과: live_export/prediction_live_<기준일>.csv  — prediction_db.csv 와 같은 열 + market, run_type=LIVE

계산 순서 (train_model.py 와 같음)
  1. 기준일까지의 자료만 남기고 build_dataset 과 같은 계산으로 입력값(특징) 53개를 만듦
     (품목 연결·짝 품목·kg 환산·제외 품목은 학습 때 값으로 고정: structure.json)
  2. 가운데 모델 → 점선 = 오늘 가격 × exp(예측 + 기간별 보정 bias)
  3. 분위 모델 q10/q90(80%), q05/q95(90%) → 하한 = min(q, 점선), 상한 = max(q, 점선)
  4. 부류별 범위 보정 (calibration) 후 다시 하한 ≤ 점선 ≤ 상한
"""
import argparse, json, os, sys, tempfile, time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
NEED = ["series.csv", "price_daily.csv", "katsale_daily.csv", "katsale_origin_daily.csv", "weather_daily.csv"]


# ── 입력 자료 읽기 ─────────────────────────────────────────────────────────
def load_csv(data):
    c = Path(data) / "clean"
    miss = [f for f in NEED if not (c / f).exists()]
    if miss:
        sys.exit(f"파일이 없습니다: {c} 안의 {', '.join(miss)}  (--data 확인)")
    rd = lambda f, **kw: pd.read_csv(c / f, encoding="utf-8-sig", low_memory=False, **kw)
    return {"series": rd("series.csv"), "price_daily": rd("price_daily.csv"),
            "katsale_daily": rd("katsale_daily.csv", dtype={"lcls": str, "mcls": str, "scls": str}, keep_default_na=False),
            "katsale_origin_daily": rd("katsale_origin_daily.csv", dtype={"lcls": str, "mcls": str}, keep_default_na=False),
            "weather_daily": rd("weather_daily.csv"),
            "season_switch": rd("season_switch.csv") if (c / "season_switch.csv").exists() else None}


def read_env(path):
    env = {}
    if path and path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return {k: os.environ.get(k, env.get(k)) for k in ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD")}


def load_db(env_path, until):
    import psycopg2
    e = read_env(env_path)
    if not e["DB_NAME"]:
        sys.exit(f".env 를 찾지 못했거나 DB_NAME 이 없습니다: {env_path}")
    cn = psycopg2.connect(host=e["DB_HOST"] or "localhost", port=e["DB_PORT"] or 5432, dbname=e["DB_NAME"],
                          user=e["DB_USER"], password=e["DB_PASSWORD"])
    q = lambda sql, *p: pd.read_sql_query(sql, cn, params=p or None)
    import warnings
    warnings.filterwarnings("ignore", message=".*pandas only supports SQLAlchemy.*")
    d = {"series": q('SELECT series_id, market, "group", category, item_name, series_name, sid, unit, kg_per_unit, '
                     'first_date, last_date, n_days FROM series'),
         "price_daily": q("SELECT series_id, date, price, unit, kind_used, rank_used FROM price_daily WHERE date <= %s", until),
         "katsale_daily": q("SELECT date, lcls, mcls, scls, qty_kg, amount FROM katsale_daily WHERE date <= %s", until),
         "katsale_origin_daily": q("SELECT date, lcls, mcls, region_group, qty_kg FROM katsale_origin_daily WHERE date <= %s", until),
         "weather_daily": q("SELECT * FROM weather_daily WHERE date <= %s", until)}
    cn.close()
    for k in ("katsale_daily", "katsale_origin_daily"):      # DB 의 NULL = 파일의 빈칸
        for c in ("lcls", "scls"):
            if c in d[k]:
                d[k][c] = d[k][c].fillna("")
    for k, v in d.items():
        for c in v.columns:
            if v[c].dtype == object and len(v) and type(v[c].dropna().iloc[0]).__name__ == "Decimal":
                v[c] = v[c].astype(float)
    return d


# ── 특징 만들기 (build_dataset 그대로) ───────────────────────────────────────
def make_features(d, until, pkg, structure):
    import build_dataset as bd
    until = pd.Timestamp(until)
    keep = set(pd.read_csv(pkg / "series_ids.csv", encoding="utf-8-sig")["sid"])
    s = d["series"].copy()
    # 도매 농산은 모델이 아는 시계열만 (새로 생긴 시계열은 학습 안 됨), 소매는 입력(반대쪽 시장 가격)으로 전부
    s = s[(s["market"] == "소매") | s["sid"].isin(keep)]
    with tempfile.TemporaryDirectory() as tmp:
        clean = Path(tmp) / "clean"
        clean.mkdir()
        s.to_csv(clean / "series.csv", index=False)
        for k in (f[:-4] for f in NEED[1:]):
            x = d[k]
            x = x[pd.to_datetime(x["date"]) <= until]
            if k == "price_daily":
                x = x[x["series_id"].isin(s["series_id"])]
            x.to_csv(clean / f"{k}.csv", index=False)
        # 품종 전환 기록: 매일 preprocess.py 가 새로 만든 것 (학습 뒤 생긴 전환도 반영). 없으면(DB 모드) 패키지의 학습 시점 파일
        sw = d.get("season_switch")
        if sw is None:
            sw = pd.read_csv(pkg / "season_switch.csv", encoding="utf-8-sig")
            print("  ※ data/clean/season_switch.csv 가 없어 학습 시점 품종 전환 기록 사용 (그 뒤 생긴 배추·무 등의 전환은 반영 안 됨)")
        sw.to_csv(clean / "season_switch.csv", index=False)   # 기준일 뒤 전환이 있어도 기준일 입력값에는 영향 없음 (비율이 상쇄됨)
        bd.DATA, bd.CLEAN = Path(tmp), clean
        import contextlib, io
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            t, _ = bd.build(frozen=structure, save=False)
    t["date"] = pd.to_datetime(t["date"])
    return t


# ── 예측 ──────────────────────────────────────────────────────────────────
# ── 예측 이유 (SHAP) ─────────────────────────────────────────────────────────
# LightGBM 의 SHAP 값(pred_contrib)을 사람이 읽을 수 있는 요인 묶음으로 합친다.
# 기여도 단위: log 변화 × 100 (≈ 몇 % 오르내리는 데 기여했나). 모든 요인 + '기본값' 을 더하면 예측 log 변화 × 100.
# factor_value: 그 요인의 대표값 (단위는 아래 VALUE 설명). 대표값이 없는 요인은 빈칸.
FACTOR_GROUPS = [
    ("도매가 최근 흐름", ["ret1", "ret3", "ret7", "ret28", "ma7_gap", "ma28_gap", "vol7", "vol28"]),
    ("작년 같은 때 대비", ["yoy"]),
    ("소매가 흐름", ["o_ret7", "o_ret28", "o_ratio_chg28"]),
    ("가락시장 반입량", ["q7_chg", "q28_yoy", "q3_gap", "import_share28"]),
    ("가락시장 경락 단가", ["kprice7_ret28", "kprice7_ret7", "kprice3_gap28", "kprice3_ret3", "kp_ratio", "kp_ratio_chg28"]),
    ("산지 쏠림", ["origin_hhi", "origin_top_share"]),
    ("산지 날씨", ["ow_t7", "ow_tmin28", "ow_rain28", "ow_sun28", "ow_frost28", "ow_cold28", "ow_heat28", "ow_heavy28",
                "ow_t7_anom", "ow_rain28_anom", "ow_sun28_anom"]),
    ("전국 날씨", ["nat_t7", "nat_rain28", "nat_sun28", "nat_frost28", "nat_heat28", "nat_t7_anom", "nat_rain28_anom"]),
    ("계절·요일", ["month", "dow", "doy_sin", "doy_cos"]),
    ("명절·김장", ["days_to_seol", "days_to_chuseok", "kimjang"]),
    ("짝 품목 가격", ["pair_ratio", "pair_ratio_chg28"]),
    ("품목 고유 성향", ["sid_cat", "cat_cat"]),
]
# 대표값: (열, 바꾸는 방법) — 화면에 "최근 7일 +5.2%" 처럼 쓰라고 함께 저장
VALUE = {
    "도매가 최근 흐름": ("ret7", lambda v: v * 100),            # 최근 7일 도매가 변화 (%)
    "작년 같은 때 대비": ("yoy", lambda v: v * 100),             # 작년 같은 날 대비 (%)
    "소매가 흐름": ("o_ret7", lambda v: v * 100),                # 소매가 7일 변화 (%)
    "가락시장 반입량": ("q7_chg", lambda v: v * 100),             # 가락시장 반입량 7일 변화 (%)
    "가락시장 경락 단가": ("kprice7_ret7", lambda v: v * 100),     # 경락 단가 7일 변화 (%)
    "산지 쏠림": ("origin_top_share", lambda v: v * 100),         # 1위 산지 비중 (%)
    "산지 날씨": ("ow_t7_anom", lambda v: v),                     # 산지 최근 7일 기온의 평년 차 (℃)
    "전국 날씨": ("nat_t7_anom", lambda v: v),                    # 전국 최근 7일 기온의 평년 차 (℃)
}


def factor_table(X, contrib, feats, rows, h, shift):
    """contrib: (행, 특징+1) SHAP 값 (마지막 열 = 평균 예측). → 요인 묶음별 기여도 표"""
    col = {f: i for i, f in enumerate(feats)}
    used = set()
    out = []
    for name, cols in FACTOR_GROUPS:
        idx = [col[c] for c in cols if c in col]
        used.update(idx)
        val = None
        if name in VALUE and VALUE[name][0] in X:
            val = VALUE[name][1](pd.to_numeric(X[VALUE[name][0]], errors="coerce").to_numpy(dtype=float))
        if name == "명절·김장":
            val = np.fmin(X["days_to_seol"].to_numpy(dtype=float), X["days_to_chuseok"].to_numpy(dtype=float))
        out.append((name, contrib[:, idx].sum(axis=1) if idx else np.zeros(len(X)), val))
    rest = [i for i in range(len(feats)) if i not in used]
    if rest:
        out.append(("기타", contrib[:, rest].sum(axis=1), None))
    out.append(("기본값", contrib[:, -1] + shift, None))           # 평균 예측 + 기간별 편향 보정
    frames = []
    for name, c, val in out:
        frames.append(pd.DataFrame({"sid": rows["sid"].to_numpy(), "h": h, "factor_name": name,
                                    "contribution": np.round(c * 100, 6),
                                    "factor_value": np.round(val, 6) if val is not None else np.nan}))
    return pd.concat(frames, ignore_index=True)


def predict(rows, pkg, meta, factors=None):
    import lightgbm as lgb
    feats = meta["features"]
    X = rows.copy()
    X["sid_cat"] = X["sid"].astype("category")
    X["cat_cat"] = X["category"].astype("category")
    for c in feats:
        if c not in X:
            X[c] = np.nan
    X = X[feats]
    bias = pd.read_csv(pkg / "bias.csv", encoding="utf-8-sig").set_index("h")["shift_log"]
    cal = pd.read_csv(pkg / "calibration.csv", encoding="utf-8-sig")
    cal = cal[cal["used"].astype(str).str.lower() == "true"]
    booster = lambda name: lgb.Booster(model_str=(pkg / "models" / name).read_text(encoding="utf-8"))
    price = rows["price"].to_numpy()
    out = []
    for h in meta["horizons"]:
        mid_booster = booster(f"wholesale_h{h}_mid.txt")
        shift = float(bias.get(h, 0.0))
        mid = mid_booster.predict(X) + shift
        if factors is not None:
            contrib = mid_booster.predict(X, pred_contrib=True)
            if not np.allclose(contrib.sum(axis=1) + shift, mid, atol=1e-6):
                sys.exit(f"예측 이유 계산이 예측값과 맞지 않습니다 (h={h})")
            factors.append(factor_table(X, contrib, feats, rows, h, shift))
        r = rows[["series_id", "sid", "category", "price_unit", "date", "price"]].copy()
        r["h"] = h
        r["pred"] = price * np.exp(mid)
        rng = {}
        for b, (lo_a, hi_a) in meta["bands"].items():
            q = lambda a: booster(f"wholesale_h{h}_q{int(round(a * 100)):02d}.txt").predict(X)
            lo, hi = np.minimum(q(lo_a), mid), np.maximum(q(hi_a), mid)
            cb = cal[(cal["h"] == h) & (cal["band"] == int(b))].set_index("category")["q_log"]
            qq = r["category"].map(cb).astype(float).to_numpy()
            if np.isnan(qq).any():
                sys.exit(f"범위 보정값이 없는 부류: {sorted(r.loc[np.isnan(qq), 'category'].unique())}")
            rng[b] = (np.minimum(lo - qq, mid), np.maximum(hi + qq, mid))
        if "80" in rng and "90" in rng:          # 90% 범위는 항상 80% 범위를 감싸도록 (train_model.py 와 같음)
            rng["90"] = (np.minimum(rng["90"][0], rng["80"][0]), np.maximum(rng["90"][1], rng["80"][1]))
        for b, (lo, hi) in rng.items():
            r[f"low{b}"] = price * np.exp(lo)
            r[f"high{b}"] = price * np.exp(hi)
        out.append(r)
    return pd.concat(out, ignore_index=True)


def compare(live, path, base):
    bt = pd.read_csv(path, encoding="utf-8-sig")
    bt = bt[bt["base_date"] == str(base.date())]
    if bt.empty:
        print(f"\n[검사] {path} 에 기준일 {base.date()} 예측이 없습니다 (시험 기간 2025-01 ~ 자료 마지막 전날 사이 평일로 지정)")
        return False
    cols = ["pred_price", "pred_low80", "pred_high80", "pred_low90", "pred_high90"]
    m = bt.merge(live, on=["series_id", "horizon_days"], how="left", suffixes=("_bt", ""))
    miss = m["pred_price"].isna().sum()
    diff = pd.DataFrame({c: (m[c] - m[c + "_bt"]).abs() for c in cols})
    rel = pd.DataFrame({c: diff[c] / m[c + "_bt"] * 100 for c in cols})
    same = (diff <= 0.11).all(axis=1)                    # 반올림 순서 차이(0.1원)까지는 같은 값
    print(f"\n[검사] 백테스트 {len(bt)}행 vs 이번 예측: 같음 {int(same.sum())} · 다름 {int((~same).sum() - miss)} · 이번에 없음 {miss}")
    print("  열별 최대 차이: " + " · ".join(f"{c.replace('pred_', '')} {diff[c].max():.1f}원({rel[c].max():.3f}%)" for c in cols))
    if (~same).sum() - miss > 0:
        bad = m.loc[~same & m["pred_price"].notna(), ["sid", "horizon_days", "pred_price_bt", "pred_price"]]
        print("  다른 줄 예:\n" + bad.head(8).to_string(index=False))
    return bool(same.all())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", default=str(HERE / "model_package_version_8"))
    ap.add_argument("--source", choices=["csv", "db"], default="csv")
    ap.add_argument("--data", default=str(HERE / "data"), help="csv: clean/ 폴더가 있는 폴더")
    ap.add_argument("--env", default=None, help="db: .env 경로 (기본: 이 폴더 / 상위 폴더)")
    ap.add_argument("--date", default=None, help="기준일 YYYY-MM-DD (기본: 도매가 자료의 마지막 날)")
    ap.add_argument("--out", default=str(HERE / "live_export"))
    ap.add_argument("--compare", default=None, help="백테스트 prediction_db.csv 경로 (과거 날짜 검사)")
    ap.add_argument("--no-factors", action="store_true", help="예측 이유(SHAP) 파일을 만들지 않음")
    a = ap.parse_args()
    pkg = Path(a.package)
    if not (pkg / "meta.json").exists():
        sys.exit(f"모델 패키지가 없습니다: {pkg}\n  먼저 python make_model_package.py")
    meta = json.loads((pkg / "meta.json").read_text(encoding="utf-8"))
    structure = json.loads((pkg / "structure.json").read_text(encoding="utf-8"))
    ids = pd.read_csv(pkg / "series_ids.csv", encoding="utf-8-sig")
    t0 = time.time()

    until = a.date or "9999-12-31"
    if a.source == "db":
        env = Path(a.env) if a.env else next((p for p in (HERE / ".env", HERE.parent / ".env") if p.exists()), None)
        d = load_db(env, until)
    else:
        d = load_csv(a.data)
    s = d["series"]
    whs = d["price_daily"].merge(s[["series_id", "market", "sid"]], on="series_id")
    whs = whs[(whs["market"] == "도매") & whs["sid"].isin(ids["sid"]) & (whs["price"] > 0)]
    base = pd.Timestamp(a.date) if a.date else pd.to_datetime(whs["date"]).max()
    print(f"모델 {meta['model']} · 자료 {a.source} · 기준일 {base.date()}")
    for k, name in (("katsale_daily", "가락시장 정산"), ("katsale_origin_daily", "가락시장 산지"), ("weather_daily", "날씨")):
        last = pd.to_datetime(d[k]["date"]).loc[lambda x: x <= base].max()
        if pd.isna(last) or last < base - pd.Timedelta(days=3):
            print(f"  ※ 경고: {name} 자료가 {last.date() if pd.notna(last) else '없음'} 까지만 있음 (기준일 {base.date()}) "
                  "→ 관련 입력값이 비어 예측이 부정확해짐. 수집·적재가 끝난 뒤 실행하세요.")

    t = make_features(d, base, pkg, structure)
    rows = t[(t["date"] == base) & (t["price"] > 0)].copy()
    rows = rows.drop(columns="series_id").merge(ids[["sid", "series_id"]], on="sid")   # AI series_id (DB 번호와 무관)
    no_price = sorted(set(ids["sid"]) - set(rows["sid"]))
    print(f"  입력값 계산 끝 ({time.time() - t0:.0f}초) · 기준일 도매가가 있는 시계열 {len(rows)} / {len(ids)}")
    if rows.empty:
        sys.exit("기준일에 도매가가 있는 시계열이 없습니다 (주말·휴일이거나 아직 자료가 안 들어옴)")

    factors = None if a.no_factors else []
    pr = predict(rows, pkg, meta, factors)
    bad = ((pr["low80"] > pr["pred"]) | (pr["pred"] > pr["high80"]) | (pr["low90"] > pr["low80"]) | (pr["high80"] > pr["high90"]))
    if bad.any() or pr[["pred", "low80", "high80", "low90", "high90"]].isna().any().any() or (pr["pred"] <= 0).any():
        sys.exit(f"예측 검사 실패 (범위 오류 {int(bad.sum())}행 또는 빈 값) → 저장하지 않음")

    num = ["pred", "low80", "high80", "low90", "high90"]
    pr[num] = pr[num].round(1)
    live = pd.DataFrame({
        "series_id": pr["series_id"], "sid": pr["sid"], "market": "도매",
        "base_date": base.strftime("%Y-%m-%d"), "horizon_days": pr["h"],
        "target_date": (base + pd.to_timedelta(pr["h"], unit="D")).dt.strftime("%Y-%m-%d"),
        "model": meta["model"], "run_type": "LIVE", "pred_price": pr["pred"],
        "pred_low80": pr["low80"], "pred_high80": pr["high80"], "pred_low90": pr["low90"], "pred_high90": pr["high90"],
        "actual_price": np.nan, "price_unit": pr["price_unit"]})
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    f = out / f"prediction_live_{base.date()}.csv"
    live.to_csv(f, index=False, encoding="utf-8-sig")
    print(f"저장: {f}  ({len(live):,}행 = 시계열 {len(rows)} × 기간 {len(meta['horizons'])}, 총 {time.time() - t0:.0f}초)")
    if factors:
        fz = pd.concat(factors, ignore_index=True).merge(ids[["sid", "series_id"]], on="sid")
        fz = fz.assign(market="도매", base_date=base.strftime("%Y-%m-%d"), model=meta["model"], run_type="LIVE")
        fz = fz.rename(columns={"h": "horizon_days"})[["series_id", "sid", "market", "base_date", "horizon_days", "model",
                                                     "run_type", "factor_name", "contribution", "factor_value"]]
        ff = out / f"factors_live_{base.date()}.csv"
        fz.to_csv(ff, index=False, encoding="utf-8-sig")
        print(f"저장: {ff}  (예측 이유 {len(fz):,}행 = 예측 {len(live):,}건 × 요인 {fz['factor_name'].nunique()}개)")
    if no_price:
        print(f"  기준일 도매가가 없어 예측 안 한 시계열 {len(no_price)}개: {', '.join(no_price[:8])}{' …' if len(no_price) > 8 else ''}")
    if a.compare:
        ok = compare(live, a.compare, base)
        print("  → 백테스트와 같음 (학습 때와 같은 방식으로 계산됨)" if ok else "  → 차이 있음: 위 내용 확인")


if __name__ == "__main__":
    main()
