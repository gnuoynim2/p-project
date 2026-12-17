"""
백엔드 전달용 파일 만들기 (모델 결과 폴더 → backend_export_<버전>/)

만드는 파일
  prediction_db.csv     가격 예측 결과 (모델 결과 그대로 + run_type, sid)
  model_score_db.csv    모델 성능 지표 (품목별 + 전체·부류별, 기준선 MAPE 포함)
  series_mapping.csv    시계열 ID ↔ 품목·품종·단위 대응
  manifest.json         모델 버전, 기간, 설정, 파일 설명, 요약 성적

실행 (p-project/data 폴더에서)
  python export_for_backend.py                                   # results_wholesale_version_8 사용
  python export_for_backend.py --results results_wholesale_version_9
"""
import argparse
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
TEST_PERIOD = "시험 2025~"


def read(p, **kw):
    if not p.exists():
        raise SystemExit(f"파일이 없습니다: {p}")
    return pd.read_csv(p, encoding="utf-8-sig", low_memory=False, **kw)


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def series_mapping(data):
    s = read(data / "clean" / "series.csv")
    w = s[(s["market"] == "도매") & (s["group"] == "농산")].copy()
    r = s[(s["market"] == "소매") & (s["group"] == "농산")][["sid", "series_id", "unit"]].drop_duplicates("sid")
    r = r.rename(columns={"series_id": "retail_series_id", "unit": "retail_unit"})
    w = w.merge(r, on="sid", how="left")
    lst = read(data / "series_list_wholesale.csv")[["series_id", "price_unit", "has_katsale"]]
    w = w.merge(lst, on="series_id", how="left")
    k = read(data / "kamis_bydate.csv", usecols=["cls", "item_code", "item_name"])
    code = k[k["cls"] == "도매"].groupby("item_name")["item_code"].agg(lambda x: x.mode().iat[0])
    w["kamis_item_code"] = w["item_name"].map(code).astype("Int64")
    w["retail_series_id"] = w["retail_series_id"].astype("Int64")
    w["price_unit"] = w["price_unit"].fillna("원/kg")
    w["has_katsale"] = w["has_katsale"].fillna(False).astype(bool)
    w = w.rename(columns={"series_name": "series", "unit": "wholesale_unit", "first_date": "first_date",
                          "last_date": "last_date", "n_days": "n_days"})
    cols = ["series_id", "sid", "item_name", "series", "category", "wholesale_unit", "kg_per_unit", "price_unit",
            "kamis_item_code", "retail_series_id", "retail_unit", "has_katsale", "first_date", "last_date", "n_days"]
    return w[cols].sort_values("series_id")


def model_scores(results, mapping, mv):
    sc = read(results / "model_score_db.csv")
    it = read(results / "metrics_by_item.csv")[["series_id", "h", "MAPE_① 오늘 가격 그대로"]]
    it = it.rename(columns={"h": "horizon_days", "MAPE_① 오늘 가격 그대로": "baseline_mape"})
    sc = sc.merge(it, on=["series_id", "horizon_days"], how="left")
    sc = sc.merge(mapping[["series_id", "sid", "category"]], on="series_id", how="left")
    sc.insert(0, "scope_type", "ITEM")
    sc.insert(1, "scope_id", sc["series_id"].astype(str))
    sc["range_width80"] = pd.NA
    m = read(results / "metrics.csv")
    base = m[m["모델"].str.startswith("①")].set_index(["h", "기간", "부류"])["MAPE(%)"]
    lg = m[(m["모델"] == "LightGBM") & m["기간"].isin(["검증 2024", TEST_PERIOD])].copy()   # 하반기 확인용 행은 내부 판단용이라 뺌
    agg = pd.DataFrame({
        "scope_type": ["ALL" if c == "전체" else "CATEGORY" for c in lg["부류"]],
        "scope_id": [None if c == "전체" else c for c in lg["부류"]],
        "series_id": pd.NA, "horizon_days": lg["h"], "model": f"LightGBM {mv}", "period": lg["기간"],
        "mape": lg["MAPE(%)"], "direction_hit": lg["방향적중(%)"], "n": lg["행"],
        "coverage80": lg["80%적중_보정후"], "coverage90": lg["90%적중_보정후"],
        "baseline_mape": [base.get(k) for k in zip(lg["h"], lg["기간"], lg["부류"])],
        "sid": None, "category": [None if c == "전체" else c for c in lg["부류"]],
        "range_width80": lg["80%폭_보정후"],
    })
    out = pd.concat([agg, sc], ignore_index=True)
    out["series_id"] = out["series_id"].astype("Int64")
    out["market"] = "도매"
    cols = ["scope_type", "scope_id", "series_id", "sid", "market", "category", "horizon_days", "model", "period", "mape",
            "baseline_mape", "direction_hit", "coverage80", "coverage90", "range_width80", "n"]
    return out[cols]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(HERE / "data" if (HERE / "data" / "clean").exists() else HERE))
    ap.add_argument("--results", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--fix-intervals", action="store_true",
                    help="(임시) 2026-12-09 이전 train_model.py 결과의 범위 오류를 바로잡아 내보냄. 수정된 코드로 다시 돌린 결과엔 필요 없음")
    a = ap.parse_args()
    data = Path(a.data).resolve()
    results = Path(a.results).resolve() if a.results else HERE / "results_wholesale_version_8"
    mv = (re.search(r"(version_\d+)", results.name) or [None, results.name])[1]
    out = Path(a.out).resolve() if a.out else HERE / f"backend_export_{mv}"
    out.mkdir(parents=True, exist_ok=True)

    mapping = series_mapping(data)
    pred = read(results / "prediction_db.csv")
    pred = pred.merge(mapping[["series_id", "sid"]], on="series_id", how="left")
    pred["run_type"] = "BACKTEST"
    pred["market"] = "도매"
    fixed_rows = 0
    if a.fix_intervals:   # 수정된 train_model.py 와 같은 규칙: 하한 ≤ 점선 ≤ 상한, 그다음 90% ⊇ 80%
        before = pred[["pred_low80", "pred_high80", "pred_low90", "pred_high90"]].copy()
        pred["pred_low80"] = np.minimum(pred["pred_low80"], pred["pred_price"])
        pred["pred_high80"] = np.maximum(pred["pred_high80"], pred["pred_price"])
        pred["pred_low90"] = np.minimum(pred["pred_low90"], pred["pred_low80"])
        pred["pred_high90"] = np.maximum(pred["pred_high90"], pred["pred_high80"])
        fixed_rows = int((before != pred[before.columns]).any(axis=1).sum())
    bad = ((pred["pred_low80"] > pred["pred_price"]) | (pred["pred_price"] > pred["pred_high80"]) |
           (pred["pred_low90"] > pred["pred_low80"]) | (pred["pred_high80"] > pred["pred_high90"]))
    if bad.any():
        bh = pred.loc[bad, "horizon_days"].value_counts().sort_index().to_dict()
        raise SystemExit(f"범위 오류 {int(bad.sum())}행 (기간별 {bh}). 수정된 train_model.py 로 다시 돌리거나, "
                         f"임시로 --fix-intervals 를 붙이세요. 내보내지 않았습니다.")
    pred = pred[["series_id", "sid", "market", "base_date", "horizon_days", "target_date", "model", "run_type", "pred_price",
                 "pred_low80", "pred_high80", "pred_low90", "pred_high90", "actual_price", "price_unit"]]
    scores = model_scores(results, mapping, mv)

    pred.to_csv(out / "prediction_db.csv", index=False, encoding="utf-8-sig")
    scores.to_csv(out / "model_score_db.csv", index=False, encoding="utf-8-sig")
    mapping.to_csv(out / "series_mapping.csv", index=False, encoding="utf-8-sig")

    m = read(results / "metrics.csv")
    t = m[(m["기간"] == TEST_PERIOD) & (m["부류"] == "전체")]
    summ = {}
    for h in sorted(t["h"].unique()):
        r = t[t["h"] == h].set_index("모델")
        lg = r.loc["LightGBM"]
        summ[str(int(h))] = {"mape": float(lg["MAPE(%)"]), "baseline_mape": float(r.filter(like="①", axis=0)["MAPE(%)"].iloc[0]),
                             "direction_hit": float(lg["방향적중(%)"]), "coverage80": float(lg["80%적중_보정후"]),
                             "coverage90": float(lg["90%적중_보정후"]), "width80": float(lg["80%폭_보정후"])}
    bias = read(results / "bias.csv")[["h", "shift_pct"]] if (results / "bias.csv").exists() else None

    files = {}
    desc = {
        "prediction_db.csv": {"용도": "가격 예측 결과 (시험 기간 과거 예측)",
                              "열": {"series_id": "시계열 ID (series_mapping.csv)", "sid": "품목|품종",
                                     "base_date": "예측 기준일", "horizon_days": "며칠 뒤 (1~7, 14, 21, 28)",
                                     "target_date": "예측 대상일", "model": "모델 이름·버전",
                                     "run_type": "BACKTEST = 과거 시험 기간 예측 / LIVE = 매일 예측 (predict_today.py)", "market": "도매 (DB 연결은 market + sid)",
                                     "pred_price": "예측 도매가 (price_unit)", "pred_low80": "80% 범위 하한",
                                     "pred_high80": "80% 범위 상한", "pred_low90": "90% 범위 하한",
                                     "pred_high90": "90% 범위 상한", "actual_price": "대상일 실제 도매가 (같은 단위)",
                                     "price_unit": "가격 단위 (보통 원/kg)"}},
        "model_score_db.csv": {"용도": "모델 성능 지표",
                               "열": {"scope_type": "ALL(전체) / CATEGORY(부류) / ITEM(품목)",
                                      "scope_id": "CATEGORY면 부류명, ITEM이면 series_id, ALL이면 빈칸",
                                      "period": "평가 기간 (시험 2025~ 를 보고용으로 사용)",
                                      "mape": "모델 평균 절대 오차율 (%)", "baseline_mape": "기준선 ① 오늘 가격 그대로의 MAPE (%)",
                                      "direction_hit": "3% 이상 움직인 경우 오르내림 적중률 (%)",
                                      "coverage80": "80% 범위 적중률 (%)", "coverage90": "90% 범위 적중률 (%)",
                                      "range_width80": "80% 범위 폭, 오늘 가격 대비 % (ALL·CATEGORY만)", "n": "평가한 예측 수"}},
        "series_mapping.csv": {"용도": "학습 당시 시계열 ID 매핑 (DB item 테이블의 id = series_id)",
                               "열": {"series_id": "시계열 ID", "sid": "품목|품종", "wholesale_unit": "KAMIS 도매 단위",
                                      "kg_per_unit": "도매 단위 1개의 kg (환산 불가 6개는 빈칸)",
                                      "price_unit": "예측 가격 단위", "kamis_item_code": "KAMIS 품목 코드",
                                      "retail_series_id": "같은 품목의 소매 시계열 ID", "has_katsale": "가락시장 정산정보 사용 여부"}},
    }
    for name in ["prediction_db.csv", "model_score_db.csv", "series_mapping.csv"]:
        p = out / name
        n = sum(1 for _ in open(p, encoding="utf-8-sig")) - 1
        files[name] = {**desc[name], "rows": n, "sha256": sha256(p)}

    manifest = {
        "project": "갈래말래 농산물 도매가 예측",
        "model_version": mv,
        "model": "LightGBM (기간별 점선 1 + 분위 범위 4, 총 50개 모델)",
        "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_results_folder": results.name,
        "target": "KAMIS 도매가, kg당 환산 (환산 불가 6개 품목은 원래 단위)",
        "n_series": int(len(mapping)),
        "horizons_days": [1, 2, 3, 4, 5, 6, 7, 14, 21, 28],
        "bands": [80, 90],
        "periods": {"train": "2016-01 ~ 2023-12 (정답 날짜 기준)", "valid": "2024-01-01 ~ 2024-12-31",
                    "test": f"2025-01-01 ~ {pred['target_date'].max()}"},
        "settings": {"mid_objective": "regression_l1", "features": 53, "use_short": True, "bias_fix": True,
                     "calib_by": "category", "fallback": False},
        "bias_shift_pct": {str(int(r.h)): float(r.shift_pct) for r in bias.itertuples()} if bias is not None else None,
        "test_summary_all": summ,
        "files": files,
        "interval_check": {"rule": "pred_low80 ≤ pred_price ≤ pred_high80, pred_low90 ≤ pred_low80, pred_high80 ≤ pred_high90",
                           "violations": 0, "fixed_on_export": fixed_rows},
        "notes": ["prediction_db.csv 는 시험 기간(2025~)의 과거 예측(BACKTEST). 오늘 기준 예측은 predict_today.py 이후 DAILY 로 별도 제공",
                  "예측 가격과 actual_price 는 같은 단위(price_unit). 실제 가격 원 단위 = kg 가격 × kg_per_unit",
                  "decision(BUY/WAIT)과 예측 근거(SHAP)는 아직 포함하지 않음"]
                 + ([f"임시본: 범위 오류 {fixed_rows}행을 내보낼 때 바로잡음 (예측값 pred_price 는 그대로). "
                     "model_score_db 의 1·2일 coverage 값은 수정 전 계산이라 다시 돌린 결과로 교체 예정"] if a.fix_intervals else []),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"완료 → {out}")
    for k, v in files.items():
        print(f"  {k:22s} {v['rows']:>9,}행")
    print("  manifest.json")


if __name__ == "__main__":
    main()
