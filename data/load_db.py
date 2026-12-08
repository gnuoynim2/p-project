"""
갈래말래 DB 적재 스크립트 (스키마 V2 + V3 적용된 PostgreSQL 대상)

넣는 것
  기초 자료  item, item_market_map, price_daily, market_trade_daily, trade_origin_daily,
             weather_daily, weather_region_daily          ← p-project/data (전처리 결과 clean/ 포함)
  AI 결과    forecast(BACKTEST), scorecard                 ← results_wholesale_version_8

실행 예 (p-project/data 폴더에서)
  pip install psycopg2-binary pandas
  python load_db.py --check                         # DB 연결과 파일만 확인, 아무것도 안 넣음
  python load_db.py                                 # 전부 넣기
  python load_db.py --only forecast scorecard       # 일부만
  python load_db.py --results results_wholesale_version_8

DB 접속 정보는 .env 파일(또는 환경 변수)에서 읽음. 코드나 화면에 비밀번호를 쓰지 말 것.
  DB_HOST=...  DB_PORT=5432  DB_NAME=gallae  DB_USER=...  DB_PASSWORD=...

다시 실행해도 안전함
  item               : id 기준으로 덮어씀 (관심 품목·메뉴·예측과의 연결은 유지)
  item_market_map    : 지우고 다시 넣음
  가격·거래량·날씨    : 지우고 다시 넣음 (TRUNCATE)
  forecast/scorecard : 같은 model_version 의 BACKTEST·성적만 지우고 다시 넣음
"""
import argparse
import io
import os
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ORDER = ["item", "item_market_map", "price_daily", "market_trade_daily", "trade_origin_daily",
         "weather_daily", "weather_region_daily", "forecast", "scorecard"]


# ── 접속 ──────────────────────────────────────────────────────────────
def read_env(path):
    env = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def connect(env_path):
    try:
        import psycopg2
    except ImportError:
        sys.exit("psycopg2 가 없습니다 →  pip install psycopg2-binary")
    env = {**read_env(env_path), **{k: v for k, v in os.environ.items() if k.startswith("DB_")}}
    need = ["DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD"]
    miss = [k for k in need if not env.get(k)]
    if miss:
        sys.exit(f".env 에 {', '.join(miss)} 가 없습니다 ({env_path})")
    return psycopg2.connect(host=env["DB_HOST"], port=env.get("DB_PORT", "5432"), dbname=env["DB_NAME"],
                            user=env["DB_USER"], password=env["DB_PASSWORD"], connect_timeout=10)


def copy_df(cur, table, df, cols):
    """DataFrame → COPY (빠름). 빈칸은 NULL."""
    buf = io.StringIO()
    df[cols].to_csv(buf, index=False, header=False, na_rep="\\N")
    buf.seek(0)
    cur.copy_expert(f"COPY {table} ({', '.join(cols)}) FROM STDIN WITH (FORMAT csv, NULL '\\N')", buf)
    return len(df)


def read(path, **kw):
    if not path.exists():
        sys.exit(f"파일이 없습니다: {path}")
    return pd.read_csv(path, encoding="utf-8-sig", low_memory=False, **kw)


# ── 원본 → 테이블 모양 ─────────────────────────────────────────────────
def build_items(data):
    s = read(data / "clean" / "series.csv")
    w = s[(s["market"] == "도매") & (s["group"] == "농산")].copy()
    r = s[(s["market"] == "소매") & (s["group"] == "농산")][["sid", "series_id", "unit"]]
    r = r.drop_duplicates("sid").rename(columns={"series_id": "retail_series_id", "unit": "retail_unit"})
    w = w.merge(r, on="sid", how="left")
    lst = read(data / "series_list_wholesale.csv")[["series_id", "price_unit", "has_katsale"]]
    w = w.merge(lst, on="series_id", how="left")
    k = read(data / "kamis_bydate.csv", usecols=["cls", "item_code", "item_name"])
    code = k[k["cls"] == "도매"].groupby("item_name")["item_code"].agg(lambda x: x.mode().iat[0])
    w["kamis_item_code"] = w["item_name"].map(code).astype("Int64").astype(str).replace("<NA>", None)
    w["price_unit"] = w["price_unit"].fillna("원/kg")
    w["has_katsale"] = w["has_katsale"].fillna(False).astype(bool)
    w = w.rename(columns={"series_id": "id", "series_name": "series", "unit": "wholesale_unit"})
    w["retail_series_id"] = w["retail_series_id"].astype("Int64")
    return w


def load_item(cur, data, items):
    cols = ["id", "sid", "item_name", "series", "category", "wholesale_unit", "kg_per_unit", "price_unit",
            "retail_unit", "retail_series_id", "has_katsale", "kamis_item_code"]
    cur.execute("CREATE TEMP TABLE _item (LIKE item INCLUDING DEFAULTS) ON COMMIT DROP")
    copy_df(cur, "_item", items, cols)
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c != "id")
    cur.execute(f"INSERT INTO item ({', '.join(cols)}) SELECT {', '.join(cols)} FROM _item "
                f"ON CONFLICT (id) DO UPDATE SET {sets}")
    cur.execute("SELECT setval(pg_get_serial_sequence('item','id'), (SELECT MAX(id) FROM item))")
    return len(items)


def load_item_market_map(cur, data, items):
    m = read(data / "item_map_used.csv")
    m = m[m["mcls"].notna()]
    m = m.merge(items[["id", "item_name", "series"]], on=["item_name", "series"], how="inner")
    m = m.rename(columns={"id": "item_id", "mcls": "market_mcls", "how": "map_method"})
    m["scls_keywords"] = m["scls_keywords"].where(m["scls_keywords"].notna() & (m["scls_keywords"] != ""))
    cur.execute("DELETE FROM item_market_map")
    return copy_df(cur, "item_market_map", m.drop_duplicates("item_id"),
                   ["item_id", "market_mcls", "scls_keywords", "map_method"])


def load_price_daily(cur, data, items):
    p = read(data / "clean" / "price_daily.csv", parse_dates=["date"])
    w = p[p["series_id"].isin(items["id"])][["series_id", "date", "price", "kind_used"]]
    w = w.rename(columns={"series_id": "item_id", "price": "wholesale_price"})
    kg = items.set_index("id")["kg_per_unit"]
    w["wholesale_price_kg"] = (w["wholesale_price"] / w["item_id"].map(kg)).where(w["item_id"].map(kg).notna(),
                                                                                 w["wholesale_price"]).round(2)
    rmap = items.dropna(subset=["retail_series_id"]).set_index("retail_series_id")["id"]
    r = p[p["series_id"].isin(rmap.index)][["series_id", "date", "price"]].copy()
    r["item_id"] = r["series_id"].map(rmap)
    r = r.rename(columns={"price": "retail_price"})[["item_id", "date", "retail_price"]]
    d = w.merge(r, on=["item_id", "date"], how="outer").rename(columns={"date": "price_date"})
    d["price_date"] = d["price_date"].dt.strftime("%Y-%m-%d")
    cur.execute("TRUNCATE price_daily")
    return copy_df(cur, "price_daily", d, ["item_id", "price_date", "retail_price", "wholesale_price",
                                           "wholesale_price_kg", "kind_used"])


def load_market_trade_daily(cur, data, items):
    k = read(data / "clean" / "katsale_daily.csv")
    k[["lcls", "mcls", "scls"]] = k[["lcls", "mcls", "scls"]].fillna("")
    k = k.rename(columns={"date": "trade_date", "qty_kg": "volume_kg", "amount": "amount_won"})
    k["amount_won"] = k["amount_won"].round().astype("int64")
    cur.execute("TRUNCATE market_trade_daily")
    return copy_df(cur, "market_trade_daily", k, ["trade_date", "lcls", "mcls", "scls", "volume_kg", "amount_won"])


def load_trade_origin_daily(cur, data, items):
    o = read(data / "clean" / "katsale_origin_daily.csv")
    o = o.rename(columns={"date": "trade_date", "qty_kg": "volume_kg"})
    o[["lcls", "mcls", "region_group"]] = o[["lcls", "mcls", "region_group"]].fillna("")
    cur.execute("TRUNCATE trade_origin_daily")
    return copy_df(cur, "trade_origin_daily", o, ["trade_date", "lcls", "mcls", "region_group", "volume_kg"])


def load_weather_daily(cur, data, items):
    a = read(data / "asos_daily.csv", dtype={"stn_id": str})
    cur.execute("SELECT id FROM weather_station")
    stations = {str(r[0]) for r in cur.fetchall()}
    a = a[a["stn_id"].isin(stations)]
    a = a.rename(columns={"stn_id": "station_id", "date": "obs_date", "avgTa": "avg_temp", "minTa": "min_temp",
                          "maxTa": "max_temp", "sumRn": "rainfall", "hr1MaxRn": "hr1_max_rain",
                          "sumSsHr": "sunshine", "ddMes": "snowfall", "avgRhm": "humidity", "avgWs": "wind_speed",
                          "maxWs": "max_wind", "maxInsWs": "max_ins_wind", "minTg": "min_grass_temp"})
    a = a.drop_duplicates(["station_id", "obs_date"])
    cur.execute("TRUNCATE weather_daily")
    return copy_df(cur, "weather_daily", a, ["station_id", "obs_date", "avg_temp", "min_temp", "max_temp", "rainfall",
                                             "hr1_max_rain", "sunshine", "snowfall", "humidity", "wind_speed",
                                             "max_wind", "max_ins_wind", "min_grass_temp"])


def load_weather_region_daily(cur, data, items):
    w = read(data / "clean" / "weather_daily.csv").rename(columns={"date": "obs_date"})
    cur.execute("TRUNCATE weather_region_daily")
    return copy_df(cur, "weather_region_daily", w, ["region_group", "obs_date", "temp_avg", "temp_min", "temp_max",
                                                    "rain_mm", "sunshine_hr", "snow_cm", "humidity", "wind_max",
                                                    "frost_share", "cold_share", "heat_share", "heavy_rain_share"])


def model_version_of(results):
    m = re.search(r"(version_\d+)", results.name)
    return m.group(1) if m else results.name


def load_forecast(cur, data, items, results):
    mv = model_version_of(results)
    f = read(results / "prediction_db.csv")
    f = f[f["series_id"].isin(items["id"])].copy()
    bad = ((f["pred_low80"] > f["pred_price"]) | (f["pred_price"] > f["pred_high80"]) |
           (f["pred_low90"] > f["pred_low80"]) | (f["pred_high80"] > f["pred_high90"]))
    if bad.any():
        raise SystemExit(f"prediction_db.csv 범위 오류 {int(bad.sum())}행 → 적재하지 않음. "
                         "수정된 train_model.py 결과나 export_for_backend.py --fix-intervals 결과를 쓰세요.")
    p = read(data / "clean" / "price_daily.csv")
    kg = items.set_index("id")["kg_per_unit"]
    p = p[p["series_id"].isin(items["id"])]
    p["base_price"] = (p["price"] / p["series_id"].map(kg)).where(p["series_id"].map(kg).notna(), p["price"])
    f = f.merge(p[["series_id", "date", "base_price"]], left_on=["series_id", "base_date"],
                right_on=["series_id", "date"], how="left")
    f["change_rate"] = (f["pred_price"] / f["base_price"] - 1).round(4)
    f = f.rename(columns={"series_id": "item_id", "pred_price": "predicted_price", "pred_low80": "lower80",
                          "pred_high80": "upper80", "pred_low90": "lower90", "pred_high90": "upper90"})
    f["model_version"], f["run_type"] = mv, "BACKTEST"
    f["base_price"] = f["base_price"].round(2)
    cur.execute("DELETE FROM forecast WHERE model_version = %s AND run_type = 'BACKTEST'", (mv,))
    return copy_df(cur, "forecast", f, ["item_id", "base_date", "target_date", "horizon_days", "predicted_price",
                                        "lower80", "upper80", "lower90", "upper90", "price_unit", "base_price",
                                        "change_rate", "model_version", "run_type"])


def load_scorecard(cur, data, items, results):
    mv = model_version_of(results)
    period = "시험 2025~"
    pr = read(results / "prediction_db.csv", usecols=["target_date"])
    start, end = "2025-01-01", pr["target_date"].max()
    m = read(results / "metrics.csv")
    m = m[m["기간"] == period]
    base = m[m["모델"].str.startswith("①")].set_index(["h", "부류"])["MAPE(%)"]
    lg = m[m["모델"] == "LightGBM"].copy()
    lg["scope_type"] = np.where(lg["부류"] == "전체", "ALL", "CATEGORY")
    lg["scope_id"] = np.where(lg["부류"] == "전체", None, lg["부류"])
    lg["baseline_mape"] = [base.get((h, c)) for h, c in zip(lg["h"], lg["부류"])]
    agg = pd.DataFrame({"scope_type": lg["scope_type"], "scope_id": lg["scope_id"], "horizon_days": lg["h"],
                        "mape": lg["MAPE(%)"], "baseline_mape": lg["baseline_mape"], "direction_hit": lg["방향적중(%)"],
                        "range_hit": lg["80%적중_보정후"], "range_hit90": lg["90%적중_보정후"],
                        "range_width80": lg["80%폭_보정후"], "n_rows": lg["행"]})
    it = read(results / "metrics_by_item.csv")
    sc = read(results / "model_score_db.csv")
    sc = sc[sc["period"] == period][["series_id", "horizon_days", "direction_hit"]]
    it = it.merge(sc, left_on=["series_id", "h"], right_on=["series_id", "horizon_days"], how="left")
    it = it[it["series_id"].isin(items["id"])]
    per = pd.DataFrame({"scope_type": "ITEM", "scope_id": it["series_id"].astype(str), "horizon_days": it["h"],
                        "mape": it["MAPE_LightGBM"], "baseline_mape": it["MAPE_① 오늘 가격 그대로"],
                        "direction_hit": it["direction_hit"], "range_hit": it["80%적중"], "range_hit90": it["90%적중"],
                        "range_width80": np.nan, "n_rows": it["행"]})
    s = pd.concat([agg, per], ignore_index=True)
    s["period_start"], s["period_end"], s["period_label"], s["model_version"] = start, end, period, mv
    s["n_rows"] = s["n_rows"].astype("Int64")
    cur.execute("DELETE FROM scorecard WHERE model_version = %s AND period_label = %s", (mv, period))
    return copy_df(cur, "scorecard", s, ["scope_type", "scope_id", "horizon_days", "period_start", "period_end",
                                         "mape", "baseline_mape", "direction_hit", "range_hit", "range_hit90",
                                         "range_width80", "n_rows", "period_label", "model_version"])


LOADERS = {"item": load_item, "item_market_map": load_item_market_map, "price_daily": load_price_daily,
           "market_trade_daily": load_market_trade_daily, "trade_origin_daily": load_trade_origin_daily,
           "weather_daily": load_weather_daily, "weather_region_daily": load_weather_region_daily,
           "forecast": load_forecast, "scorecard": load_scorecard}


def main():
    ap = argparse.ArgumentParser(description="갈래말래 DB 적재")
    ap.add_argument("--data", default=str(HERE), help="p-project/data 폴더 (clean/ 이 들어 있는 곳)")
    ap.add_argument("--results", default=None, help="모델 결과 폴더 (기본: data 안의 results_wholesale_version_8)")
    ap.add_argument("--env", default=None, help=".env 경로 (기본: data 폴더의 .env)")
    ap.add_argument("--only", nargs="+", choices=ORDER, help="이 테이블만")
    ap.add_argument("--check", action="store_true", help="연결·파일만 확인하고 아무것도 넣지 않음")
    a = ap.parse_args()

    data = Path(a.data).resolve()
    results = Path(a.results).resolve() if a.results else data / "results_wholesale_version_8"
    env_path = Path(a.env) if a.env else data / ".env"
    todo = [t for t in ORDER if not a.only or t in a.only]
    if any(t in ("forecast", "scorecard") for t in todo) and not results.exists():
        sys.exit(f"결과 폴더가 없습니다: {results}  →  --results 로 지정")

    items = build_items(data)
    print(f"품목 {len(items)}개 (kg 환산 불가 {items['kg_per_unit'].isna().sum()}개) · 모델 버전 {model_version_of(results)}")
    conn = connect(env_path)
    print("DB 연결 성공")
    if a.check:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('market_trade_daily'), to_regclass('weather_region_daily')")
            ok = all(cur.fetchone())
        print("V3 스키마 적용됨" if ok else "V3 스키마가 아직 적용되지 않았습니다 (V3__align_with_ai_model.sql)")
        conn.close()
        return

    for t in todo:
        with conn, conn.cursor() as cur:            # 테이블마다 한 트랜잭션: 실패하면 그 테이블만 되돌림
            fn = LOADERS[t]
            n = fn(cur, data, items, results) if t in ("forecast", "scorecard") else fn(cur, data, items)
            print(f"  {t:22s} {n:>10,}행")
    conn.close()
    print("완료")


if __name__ == "__main__":
    main()
