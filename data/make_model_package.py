"""
학습 결과 → 매일 예측용 모델 패키지 (predict_today.py 가 읽는 폴더)

  python make_model_package.py                                   # results_wholesale_version_8 → model_package_version_8
  python make_model_package.py --results results_wholesale_version_9

※ 그 모델을 학습할 때 쓴 data/ 로 실행해야 함 (학습 시점의 품목 연결·짝 품목·kg 환산을 그대로 기록)

패키지 안
  models/*.txt          모델 50개 (10개 기간 × 가운데·q10·q90·q05·q95)
  bias.csv              기간별 점선 보정 (shift_log)
  calibration.csv       기간·범위·부류별 범위 보정 (used=True 줄)
  season_switch.csv     제철 품종 전환 기록 (DB 에 없음)
  structure.json        학습 시점 구조: kg 환산, 정산정보 품목 연결, 짝 품목, 거래 적어 제외한 품목
  series_ids.csv        예측 대상 시계열 (sid, market, AI series_id, 부류, 단위)
  meta.json             모델 이름·기간·범위·특징 목록
"""
import argparse, json, shutil, sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
HORIZONS = [1, 2, 3, 4, 5, 6, 7, 14, 21, 28]
BANDS = {80: (0.10, 0.90), 90: (0.05, 0.95)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=str(HERE / "results_wholesale_version_8"))
    ap.add_argument("--data", default=str(HERE / "data"))
    ap.add_argument("--out", default=None, help="기본: model_package_<버전>")
    a = ap.parse_args()
    res, data = Path(a.results), Path(a.data)
    version = res.name.replace("results_wholesale_", "")
    out = Path(a.out) if a.out else HERE / f"model_package_{version}"

    need = [res / "bias.csv", res / "calibration.csv", data / "clean" / "season_switch.csv"] + \
           [res / "models" / f"wholesale_h{h}_{k}.txt" for h in HORIZONS for k in ("mid", "q10", "q90", "q05", "q95")]
    miss = [str(p) for p in need if not p.exists()]
    if miss:
        sys.exit("파일이 없습니다:\n  " + "\n  ".join(miss[:5]) + (f"\n  … 외 {len(miss) - 5}개" if len(miss) > 5 else ""))

    print("학습 시점 구조 계산 중 (build_dataset 과 같은 계산, 30초쯤)…")
    import build_dataset as bd
    bd.DATA, bd.CLEAN = data, data / "clean"
    t, structure = bd.build(save=False)

    if out.exists():
        shutil.rmtree(out)
    (out / "models").mkdir(parents=True)
    for p in (res / "models").glob("wholesale_h*_*.txt"):
        shutil.copy2(p, out / "models" / p.name)
    for p in (res / "bias.csv", res / "calibration.csv", data / "clean" / "season_switch.csv"):
        shutil.copy2(p, out / p.name)
    (out / "structure.json").write_text(json.dumps(structure, ensure_ascii=False, indent=1), encoding="utf-8")

    sids = (t.groupby("sid").agg(series_id=("series_id", "first"), category=("category", "first"),
                                 item_name=("item_name", "first"), series=("series", "first"),
                                 price_unit=("price_unit", "first"), last_date=("date", "max"))
             .reset_index().assign(market="도매"))
    sids[["series_id", "sid", "market", "category", "item_name", "series", "price_unit", "last_date"]].to_csv(
        out / "series_ids.csv", index=False, encoding="utf-8-sig")

    first = (out / "models" / "wholesale_h1_mid.txt").read_text(encoding="utf-8")
    feats = next(l for l in first.splitlines() if l.startswith("feature_names=")).split("=", 1)[1].split()
    meta = {"model": f"LightGBM {version}", "version": version, "target": "log(도매가[t+h] / 도매가[t])",
            "horizons": HORIZONS, "bands": {str(b): list(al) for b, al in BANDS.items()},
            "features": feats, "n_series": len(sids), "data_last_date": str(pd.Timestamp(t["date"].max()).date())}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"완료: {out}\n  모델 {len(list((out / 'models').glob('*.txt')))}개 · 시계열 {len(sids)}개 · 특징 {len(feats)}개 "
          f"· 거래 적어 제외 {len(structure['excluded'])}개 · 짝 품목 {len(structure['pairs'])}개")


if __name__ == "__main__":
    main()
