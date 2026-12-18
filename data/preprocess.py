"""
전처리 (version_2): 원본 자료 → DB에 그대로 넣을 수 있는 깨끗한 표 (data/clean/)

  python preprocess.py

순서: 원본(data/) → [preprocess.py] → 정리된 표(data/clean/) → [build_dataset.py] → 학습 표 → [train_model.py]
백엔드는 data/clean/ 의 표와 schema.sql 로 PostgreSQL 테이블을 만들고, train_model.py 결과(results/*_db.csv)를 넣으면 됨.

data/ 에 필요한 원본
  필수  kamis_bydate.csv, katsale_items.csv, katsale_origin.csv, asos_daily.csv
  선택  wipan_daily.csv, sst_daily.csv, slaughter_daily.csv, 가축전염병*.csv   (없으면 그 표만 건너뜀)

결과 (data/clean/)
  series.csv              시계열(품목·품종) 목록, series_id 부여        → DB series
  price_daily.csv         일별 가격 (소매·도매), 0원·중복 제거          → DB price_daily
  katsale_daily.csv       가락시장 일별 거래량·금액 (품목 소분류별)        → DB katsale_daily
  katsale_origin_daily.csv 가락시장 일별 산지(지역 묶음)별 거래량          → DB katsale_origin_daily
  weather_daily.csv       지역 묶음(9개)별 일별 날씨                    → DB weather_daily
  wipan_daily.csv         수협 위판 일별 (상태 이름 통일)                → DB wipan_daily
  sst_daily.csv           해역별 일별 수온·평년 편차                    → DB sst_daily
  slaughter_daily.csv     일별 도축 두수 (영문 열 이름, 휴일 = 0)          → DB slaughter_daily
  disease_event.csv       가축 전염병 발생 건 (질병 이름 통일)             → DB disease_event
  schema.sql              위 표 + 예측·성적표 테이블 만드는 SQL
  preprocess_report.txt   표마다 행 수·기간·제거한 행 수 (점검용)

정리 규칙
  - KAMIS 가격 0원 = 그날 조사 안 함 → 제거 (0원이 그대로 있으면 변화율이 무한대·-100%가 됨)
  - KAMIS 같은 날 같은 품목이 두 번 오면(당일·1일전 응답이 겹침) 하나만
  - 축산 '도매'는 KAMIS가 소매와 같은 값을 줘서 제외
  - 등급(상품·중품…)은 시계열마다 하나만 고르고, 제철 품종(봄·고랭지·가을·월동)은 하나로 이어붙임
    (version_2: 두 품종이 겹치는 날은 새 품종을 쓰고, 전환 날짜·가격 비율을 season_switch.csv 에 기록)
  - series_id 는 (구분, 부류, 품목, 품종) 이름 순서로 매김 → 원본이 같으면 다시 돌려도 같은 번호
"""
import re
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
CLEAN = DATA / "clean"
START = "2016-01-01"

SEASONS = {"봄", "여름(고랭지)", "고랭지", "가을", "월동"}
# 등급처럼 '같은 물건의 품질'을 나타내는 값 → 시계열마다 하나만 고름(앞쪽 우선)
QUALITY = ["상품", "1+등급", "中", "M과", "중멸", "-", "1등급", "1++등급", "大", "L과", "대멸", "중품", "小", "S과", "세멸"]
GROUP = {"채소류": "농산", "과일류": "농산", "식량작물": "농산", "특용작물": "농산", "축산물": "축산", "수산물": "수산"}

# 시도 → 지역 묶음 (날씨 관측소 묶음과 같은 이름)
SIDO_NORM = [("서울", "수도권"), ("경기", "수도권"), ("인천", "수도권"), ("강원", "강원"), ("충청북", "충북"), ("충북", "충북"),
             ("충청남", "충남"), ("충남", "충남"), ("대전", "충남"), ("세종", "충남"), ("전북", "전북"), ("전라북", "전북"),
             ("전남", "전남"), ("전라남", "전남"), ("광주", "전남"), ("경상북", "경북"), ("경북", "경북"), ("대구", "경북"),
             ("경상남", "경남"), ("경남", "경남"), ("부산", "경남"), ("울산", "경남"), ("제주", "제주")]
SIDO_STN = {  # 지역 묶음 → ASOS 관측소
    "수도권": ["108", "119", "203"], "강원": ["100", "216", "101", "105", "114"], "충북": ["131", "221"],
    "충남": ["232", "236", "129"], "전북": ["146", "245"], "전남": ["156", "165", "261", "262", "174"],
    "경북": ["136", "278", "281", "143"], "경남": ["192", "288", "155"], "제주": ["184", "189", "188"],
}
WIPAN_STATE = {"활어": "활", "(활)": "활", "선어": "선어", "(냉장/신선)": "선어", "냉동": "냉동", "(냉동)": "냉동",
               "건어": "건", "(건)": "건"}   # 나머지(없음·가공·기타) → 기타
DISEASE_CODE = {"고병원성조류인플루엔자": "ai", "아프리카돼지열병": "asf", "구제역": "fmd", "럼피스킨병": "lsd"}  # 나머지 → other
SLAUGHTER_RENAME = {
    "포유_소계": "cattle", "포유_한우": "hanwoo", "포유_젖소": "dairy_cow", "포유_육우": "beef_cattle", "포유_돼지": "pig",
    "가금_닭_소계": "chicken", "가금_닭_육계": "broiler", "가금_닭_삼계": "samgye", "가금_닭_산란노계": "spent_hen",
    "가금_닭_토종닭": "native_chicken", "가금_오리": "duck",
}   # 누계(누적) 열은 버림 — 일별 값에서 언제든 다시 계산 가능

REPORT = []
SWITCHES = []   # 제철 시계열의 품종 전환 기록


def log(msg):
    print(msg)
    REPORT.append(msg)


def read_any(path, **kw):
    for enc in ("utf-8-sig", "cp949"):
        try:
            return pd.read_csv(path, encoding=enc, **kw)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"인코딩을 읽을 수 없음: {path}")


def save(df, name):
    df.to_csv(CLEAN / name, index=False, encoding="utf-8-sig")
    rng = ""
    if "date" in df and len(df):
        rng = f" · {pd.to_datetime(df['date']).min():%Y-%m-%d} ~ {pd.to_datetime(df['date']).max():%Y-%m-%d}"
    log(f"    → clean/{name}: {len(df):,}행{rng}")


def norm_sido(s):
    s = str(s)
    for k, v in SIDO_NORM:
        if s.startswith(k):
            return v
    return "수입" if s not in ("미상", "", "nan") else "미상"


KG_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g)(?![a-z])")


def kg_per_unit(unit):
    """가격 단위의 무게(kg). '10kg(그물망 3포기)' → 10, '100g' → 0.1, '1개'·'50개'·'1접' → 빈칸(무게 아님)."""
    m = KG_RE.search(str(unit))
    if not m:
        return np.nan
    v = float(m.group(1))
    return v if m.group(2) == "kg" else v / 1000


def label_of(kind, unit):
    kind, unit = str(kind), str(unit)
    suf = f"({unit})"
    return kind[: -len(suf)] if unit and kind.endswith(suf) else kind


# ── 1. KAMIS 가격 ──────────────────────────────────────────────────────
def p_kamis():
    log("[1] KAMIS 가격")
    d = read_any(DATA / "kamis_bydate.csv", dtype={"item_code": str, "kind_code": str, "rank_code": str})
    n0 = len(d)
    d["date"] = pd.to_datetime(d["date"])
    d["price"] = pd.to_numeric(d["price"], errors="coerce")
    for c in ("cls", "category", "item_name", "kind_name", "rank", "unit"):
        d[c] = d[c].astype(str).str.strip()
    d = d[d["date"] >= START]
    n1 = len(d)
    zero = (d["price"] <= 0) | d["price"].isna()
    d = d[~zero]
    n2 = len(d)
    d = d[~((d["category"] == "축산물") & (d["cls"] == "도매"))]
    n3 = len(d)
    d = d.drop_duplicates(["date", "cls", "item_code", "kind_code", "rank_code"])
    n4 = len(d)
    log(f"    원본 {n0:,}행 → 2016년 이전 {n0 - n1:,} · 가격 0원/빈칸 {n1 - n2:,} · 축산 도매 {n2 - n3:,} · 중복 {n3 - n4:,}행 제거")

    d["label"] = [label_of(k, u) for k, u in zip(d["kind_name"], d["unit"])]
    parts = []
    for (cls, item, label), g in d.groupby(["cls", "item_name", "label"]):
        ranks = set(g["rank"])
        if ranks <= set(QUALITY):                       # 품질 등급 → 하나만
            pick = next(r for r in QUALITY if r in ranks)
            g = g[g["rank"] == pick].copy()
            g["rank_used"] = pick
        else:                                           # 원산지·부위 등 → 별도 시계열
            g = g.copy()
            g["label"] = g["label"] + "/" + g["rank"]
            g["rank_used"] = g["rank"]
        parts.append(g)
    d = pd.concat(parts)

    keep = []
    for (cls, item), g in d.groupby(["cls", "item_name"]):
        labels = set(g["label"])
        drop = {l for l in labels if l.startswith("햇") and any(not o.startswith("햇") for o in labels)}
        g = g[~g["label"].isin(drop)].copy()
        labels = set(g["label"])
        if len(labels) > 1 and labels <= SEASONS:       # 계절 품종 이어붙이기
            # version_2: 두 품종이 같은 날 함께 조사되면 '새로 시작한 품종'을 씀 (끝물 가격 튐 방지)
            g = g.sort_values(["label", "date"]).copy()
            gap = g.groupby("label")["date"].diff().dt.days
            g["run"] = (gap.isna() | (gap > 45)).groupby(g["label"]).cumsum()
            g["run_start"] = g.groupby(["label", "run"])["date"].transform("min")
            g = g.sort_values(["date", "run_start"], ascending=[True, False])
            allp = g.drop_duplicates(["date", "label"]).set_index(["date", "label"])["price"]
            g = g.drop_duplicates(["date"]).sort_values("date")
            # 품종이 바뀐 날과 그날 '새 품종 ÷ 옛 품종' 가격 비율 기록 (학습 표에서 과거 가격 수준을 맞출 때 사용)
            prev = g["label"].shift()
            for _, r in g[prev.notna() & (g["label"] != prev)].iterrows():
                old = prev.loc[_]
                # 옛 품종 기준가 = 전환일까지 최근 2주 안의 마지막 5개 가격의 중앙값 (끝물 하루 튀는 값에 휘둘리지 않게)
                o = allp.xs(old, level="label").sort_index()
                o = o[(o.index <= r["date"]) & (o.index >= r["date"] - pd.Timedelta(days=14))].tail(5)
                overlap = (r["date"], old) in allp.index
                ratio = r["price"] / o.median() if len(o) and o.median() > 0 else np.nan
                SWITCHES.append({"market": cls, "item_name": item, "sid": item + "|제철", "switch_date": r["date"].strftime("%Y-%m-%d"),
                                 "from_kind": old, "to_kind": r["label"], "ratio": round(ratio, 6) if pd.notna(ratio) else np.nan,
                                 "same_day": overlap})
            g["series"], g["kind_used"] = "제철", g["label"]
            g["unit"] = g["unit"].mode().iat[0]
            g = g.drop(columns=["run", "run_start"])
        else:
            g["series"], g["kind_used"] = g["label"], g["label"]
        keep.append(g)
    d = pd.concat(keep)
    d = d.drop_duplicates(["date", "cls", "item_name", "series"])   # 같은 시계열 같은 날 두 값이면 하나만
    d["sid"] = d["item_name"] + "|" + d["series"]

    s = (d.groupby(["cls", "category", "item_name", "series", "sid"])
           .agg(unit=("unit", lambda u: u.mode().iat[0]), first_date=("date", "min"), last_date=("date", "max"),
                n_days=("date", "size"))
           .reset_index())
    s["market_order"] = s["cls"].map({"소매": 0, "도매": 1})
    s = s.sort_values(["market_order", "category", "item_name", "series"]).drop(columns="market_order").reset_index(drop=True)
    s.insert(0, "series_id", np.arange(1, len(s) + 1))
    s["group"] = s["category"].map(GROUP)
    s["kg_per_unit"] = s["unit"].map(kg_per_unit)     # 가격 ÷ kg_per_unit = kg당 가격 (무게 단위가 아니면 빈칸)
    s = s.rename(columns={"cls": "market", "series": "series_name"})
    s = s[["series_id", "market", "group", "category", "item_name", "series_name", "sid", "unit", "kg_per_unit",
           "first_date", "last_date", "n_days"]]
    for c in ("first_date", "last_date"):
        s[c] = s[c].dt.strftime("%Y-%m-%d")

    p = d.merge(s[["series_id", "market", "sid"]], left_on=["cls", "sid"], right_on=["market", "sid"])
    p = p[["series_id", "date", "price", "unit", "kind_used", "rank_used"]].sort_values(["series_id", "date"])
    p["date"] = p["date"].dt.strftime("%Y-%m-%d")
    log(f"    소매 시계열 {(s['market'] == '소매').sum()}개 · 도매 시계열 {(s['market'] == '도매').sum()}개")
    sw = pd.DataFrame(SWITCHES)
    if len(sw):
        sw.to_csv(CLEAN / "season_switch.csv", index=False, encoding="utf-8-sig")
        for (m, it), x in sw.groupby(["market", "item_name"]):
            log(f"    제철 품종 전환 {m} {it}: {len(x)}번 (전환일에 두 품종이 함께 조사된 경우 {int(x['same_day'].sum())}번)")
        log(f"    → clean/season_switch.csv: {len(sw)}행 (전환 날짜, 옛→새 품종, 가격 비율)")
    save(s, "series.csv")
    save(p, "price_daily.csv")


# ── 2. 가락시장 정산정보 ────────────────────────────────────────────────
def p_katsale():
    log("[2] 가락시장 정산정보")
    it = read_any(DATA / "katsale_items.csv", dtype=str, keep_default_na=False)
    n0 = len(it)
    for c in ("qty", "amount"):
        it[c] = pd.to_numeric(it[c], errors="coerce").fillna(0)
    for c in ("lcls", "mcls", "scls"):
        it[c] = it[c].str.strip()
    neg = int((it["qty"] < 0).sum())
    it = it[it["date"] >= START]
    k = (it.groupby(["date", "lcls", "mcls", "scls"], as_index=False)[["qty", "amount"]].sum()
           .rename(columns={"qty": "qty_kg"}))
    log(f"    품목 원본 {n0:,}행 → 날짜·품목 소분류별 {len(k):,}행 (수량 단위 kg)")
    log(f"    수량이 음수인 행 {neg}개(정정·취소)는 지우지 않고 그날 합계에서 빼는 방식으로 반영")
    save(k, "katsale_daily.csv")

    og = read_any(DATA / "katsale_origin.csv", dtype=str, keep_default_na=False)
    og["qty"] = pd.to_numeric(og["qty"], errors="coerce").fillna(0)
    og["region_group"] = og["origin_sido"].map(norm_sido)
    o = (og[og["date"] >= START].groupby(["date", "lcls", "mcls", "region_group"], as_index=False)["qty"].sum()
           .rename(columns={"qty": "qty_kg"}))
    log(f"    산지 원본 {len(og):,}행 → 날짜·품목·지역묶음별 {len(o):,}행 (지역: 9개 묶음 + 수입 + 미상)")
    save(o, "katsale_origin_daily.csv")


# ── 3. 날씨 ────────────────────────────────────────────────────────────
def p_weather():
    log("[3] 날씨 (ASOS 30곳 → 지역 묶음 9개)")
    w = read_any(DATA / "asos_daily.csv", dtype={"stn_id": str})
    for c in ("sumRn", "ddMes", "hr1MaxRn"):
        w[c] = w[c].fillna(0)                 # 빈칸 = 비·눈 없음
    w["frost"] = (w["minTa"] <= 0).astype(float).where(w["minTa"].notna())
    w["cold"] = (w["minTa"] <= -10).astype(float).where(w["minTa"].notna())
    w["heat"] = (w["maxTa"] >= 33).astype(float).where(w["maxTa"].notna())
    w["heavy"] = (w["sumRn"] >= 80).astype(float)
    stn2grp = {s: g for g, ss in SIDO_STN.items() for s in ss}
    w["region_group"] = w["stn_id"].map(stn2grp)
    w = w.dropna(subset=["region_group"])
    w = w[w["date"] >= "2006-01-01"]
    cols = ["avgTa", "minTa", "maxTa", "sumRn", "sumSsHr", "ddMes", "avgRhm", "maxWs", "frost", "cold", "heat", "heavy"]
    g = w.groupby(["region_group", "date"], as_index=False)[cols].mean().round(3)
    g = g.rename(columns={"avgTa": "temp_avg", "minTa": "temp_min", "maxTa": "temp_max", "sumRn": "rain_mm",
                          "sumSsHr": "sunshine_hr", "ddMes": "snow_cm", "avgRhm": "humidity", "maxWs": "wind_max",
                          "frost": "frost_share", "cold": "cold_share", "heat": "heat_share", "heavy": "heavy_rain_share"})
    log("    *_share = 그 묶음 관측소 중 서리(최저 0℃ 이하)·한파(-10℃ 이하)·폭염(33℃ 이상)·호우(80mm 이상)인 곳의 비율")
    g = g.sort_values(["region_group", "date"]).reset_index(drop=True)  # 결측 보정(12/17)
    _num = [c for c in g.columns if c not in ("region_group", "date")]; g[_num] = g.groupby("region_group")[_num].ffill()
    save(g, "weather_daily.csv")


# ── 4. 수협 위판 ────────────────────────────────────────────────────────
def p_wipan():
    p = DATA / "wipan_daily.csv"
    if not p.exists():
        log("[4] 위판: 원본 없음 → 건너뜀")
        return
    log("[4] 수협 위판")
    w = read_any(p, dtype={"code": str})
    w["date"] = pd.to_datetime(w["date"].astype(str).str.strip().str.strip("'\""), errors="coerce")
    w = w.dropna(subset=["date"])
    w["item"] = w["item"].astype(str).str.strip()
    w["state_group"] = w["state"].astype(str).str.strip().map(WIPAN_STATE).fillna("기타")
    for c in ("kg", "amount"):
        w[c] = pd.to_numeric(w[c], errors="coerce").fillna(0)
    o = w.groupby(["date", "code", "item", "state_group"], as_index=False)[["kg", "amount"]].sum()
    o["date"] = o["date"].dt.strftime("%Y-%m-%d")
    days = pd.to_datetime(pd.Series(o["date"].unique())).dt.to_period("M").value_counts().sort_index()
    short = days[days < 20]
    log(f"    상태 이름 통일: 활어/(활)→활, 선어/(냉장/신선)→선어, 냉동/(냉동)→냉동, 건어/(건)→건, 나머지→기타")
    if len(short):
        log("    ※ 자료가 있는 날이 20일 미만인 달: " + ", ".join(f"{p}({n}일)" for p, n in short.items()))
    save(o, "wipan_daily.csv")


# ── 5. 수온 ────────────────────────────────────────────────────────────
def p_sst():
    p = DATA / "sst_daily.csv"
    if not p.exists():
        log("[5] 수온: 원본 없음 → 건너뜀")
        return
    log("[5] 수온")
    x = read_any(p)
    x["date"] = pd.to_datetime(x["date"])
    x = x.drop_duplicates("date").sort_values("date")
    x["date"] = x["date"].dt.strftime("%Y-%m-%d")
    log("    열: <해역>_sst(수온 ℃), <해역>_anom(평년 대비 편차 ℃) · 해역 west/south/jeju/east/ecs_north")
    save(x, "sst_daily.csv")


# ── 6. 도축 ────────────────────────────────────────────────────────────
def p_slaughter():
    p = DATA / "slaughter_daily.csv"
    if not p.exists():
        log("[6] 도축: 원본 없음 → 건너뜀")
        return
    log("[6] 도축 두수")
    x = read_any(p)
    x["date"] = pd.to_datetime(x["date"])
    cols = [c for c in SLAUGHTER_RENAME if c in x]
    x = x.set_index("date").sort_index()[cols].rename(columns=SLAUGHTER_RENAME)
    x = x.reindex(pd.date_range(x.index.min(), x.index.max())).fillna(0).astype("int64")   # 빈칸 = 그날 도축 없음(휴일)
    x = x.rename_axis("date").reset_index()
    x["date"] = x["date"].dt.strftime("%Y-%m-%d")
    log("    열: " + ", ".join(f"{v}({k.split('_')[-1]})" for k, v in SLAUGHTER_RENAME.items() if k in cols))
    save(x, "slaughter_daily.csv")


# ── 7. 가축 전염병 ──────────────────────────────────────────────────────
def p_disease():
    cand = sorted(DATA.glob("가축전염병*.csv"))
    if not cand:
        log("[7] 전염병: 원본 없음 → 건너뜀")
        return
    log("[7] 가축 전염병")
    d = read_any(cand[0], dtype=str)
    col = lambda key: next((c for c in d.columns if key in c), None)
    o = pd.DataFrame({
        "date": pd.to_datetime(d[col("발생일자")], errors="coerce"),
        "disease_name": d[col("질병명")].astype(str).str.replace(" ", "", regex=False).replace({"가금티프스": "가금티푸스"}),
        "species": d[col("축종")].astype(str).str.strip() if col("축종") else "",
        "region_code": d[col("지역코드")].astype(str).str.strip() if col("지역코드") else "",
        "heads": pd.to_numeric(d[col("두수")], errors="coerce").fillna(0).astype("int64") if col("두수") else 0,
    })
    o = o.dropna(subset=["date"]).sort_values("date")
    o["disease_code"] = o["disease_name"].map(DISEASE_CODE).fillna("other")
    o["date"] = o["date"].dt.strftime("%Y-%m-%d")
    o = o[["date", "disease_code", "disease_name", "species", "region_code", "heads"]]
    log("    이름 통일: 띄어쓰기 제거(고병원성 조류인플루엔자 → 고병원성조류인플루엔자), 가금티프스 → 가금티푸스")
    log("    disease_code: " + ", ".join(f"{v}={k}({(o['disease_code'] == v).sum()}건)" for k, v in DISEASE_CODE.items())
        + f", other={(o['disease_code'] == 'other').sum()}건 (결핵·브루셀라 등, 학습엔 안 씀)")
    save(o, "disease_event.csv")


# ── 8. DB 테이블 정의 ───────────────────────────────────────────────────
SCHEMA = """-- 갈래말래 PostgreSQL 테이블 (preprocess.py 가 만듦)
-- 적재 예시 (psql):  \\copy series FROM 'data/clean/series.csv' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')

-- ① 서비스에 꼭 필요한 표 ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS series (            -- 품목·품종 (시계열) 목록
    series_id    INTEGER PRIMARY KEY,
    market       VARCHAR(10)  NOT NULL,          -- 소매 / 도매
    "group"      VARCHAR(10)  NOT NULL,          -- 농산 / 축산 / 수산
    category     VARCHAR(20)  NOT NULL,          -- KAMIS 부류 (채소류 등)
    item_name    VARCHAR(50)  NOT NULL,          -- 품목 (배추)
    series_name  VARCHAR(100) NOT NULL,          -- 품종 (제철, 후지 …)
    sid          VARCHAR(150) NOT NULL,          -- 품목|품종 (모델에서 쓰는 이름)
    unit         VARCHAR(30),                    -- 가격 단위 (10kg, 1포기, 100g …)
    kg_per_unit  NUMERIC(10,4),                  -- 단위 무게(kg). 가격 ÷ 이 값 = kg당 가격. 무게 단위가 아니면 NULL
    first_date   DATE,
    last_date    DATE,
    n_days       INTEGER
);

CREATE TABLE IF NOT EXISTS price_daily (       -- 실제 가격
    series_id    INTEGER NOT NULL REFERENCES series(series_id),
    date         DATE    NOT NULL,
    price        NUMERIC(12,2) NOT NULL,         -- 원
    unit         VARCHAR(30),
    kind_used    VARCHAR(100),                   -- 그날 쓴 품종 (제철 시계열은 봄·고랭지 등)
    rank_used    VARCHAR(30),                    -- 그날 쓴 등급
    PRIMARY KEY (series_id, date)
);

CREATE TABLE IF NOT EXISTS prediction (        -- 모델 예측 (train_model.py → results_wholesale/prediction_db.csv)
    series_id    INTEGER NOT NULL REFERENCES series(series_id),
    base_date    DATE    NOT NULL,               -- 예측한 날 (이 날까지의 자료만 사용)
    horizon_days INTEGER NOT NULL,               -- 1~7 / 14 / 21 / 28
    target_date  DATE    NOT NULL,               -- base_date + horizon_days (평일만)
    model        VARCHAR(60) NOT NULL,           -- 예: LightGBM version_1
    pred_price   NUMERIC(12,2),                  -- 예측값 (화면의 점선)
    pred_low80   NUMERIC(12,2),                  -- 80% 범위 아래
    pred_high80  NUMERIC(12,2),                  -- 80% 범위 위
    pred_low90   NUMERIC(12,2),                  -- 90% 범위 아래
    pred_high90  NUMERIC(12,2),                  -- 90% 범위 위
    actual_price NUMERIC(12,2),                  -- 지나간 날이면 실제값, 아니면 빈칸
    price_unit   VARCHAR(30),                    -- 원/kg (kg 환산 안 되는 품목은 원/50개 등)
    PRIMARY KEY (series_id, base_date, horizon_days, model)
);

CREATE TABLE IF NOT EXISTS model_score (       -- 예측 성적표 (train_model.py → results_wholesale/model_score_db.csv)
    series_id    INTEGER NOT NULL REFERENCES series(series_id),
    horizon_days INTEGER NOT NULL,
    model        VARCHAR(60) NOT NULL,
    period       VARCHAR(20) NOT NULL,           -- 시험 2025~
    mape         NUMERIC(8,2),                   -- 평균 오차율 %
    direction_hit NUMERIC(6,1),                  -- 방향 적중률 %
    n            INTEGER,
    coverage80   NUMERIC(6,1),                   -- 실제 가격이 80% 범위 안에 들어간 비율 %
    coverage90   NUMERIC(6,1),                   -- 실제 가격이 90% 범위 안에 들어간 비율 %
    PRIMARY KEY (series_id, horizon_days, model, period)
);

-- ② 참고 자료 표 (화면에 원인·이슈를 보여 줄 때 사용, 없어도 서비스는 동작) ──────────
CREATE TABLE IF NOT EXISTS weather_daily (
    region_group VARCHAR(10) NOT NULL, date DATE NOT NULL,
    temp_avg NUMERIC(6,2), temp_min NUMERIC(6,2), temp_max NUMERIC(6,2), rain_mm NUMERIC(8,2),
    sunshine_hr NUMERIC(6,2), snow_cm NUMERIC(6,2), humidity NUMERIC(6,2), wind_max NUMERIC(6,2),
    frost_share NUMERIC(5,3), cold_share NUMERIC(5,3), heat_share NUMERIC(5,3), heavy_rain_share NUMERIC(5,3),
    PRIMARY KEY (region_group, date)
);
CREATE TABLE IF NOT EXISTS katsale_daily (
    date DATE NOT NULL, lcls VARCHAR(30), mcls VARCHAR(50), scls VARCHAR(100),
    qty_kg NUMERIC(14,1), amount NUMERIC(16,0)
);
CREATE TABLE IF NOT EXISTS katsale_origin_daily (
    date DATE NOT NULL, lcls VARCHAR(30), mcls VARCHAR(50), region_group VARCHAR(10), qty_kg NUMERIC(14,1)
);
CREATE TABLE IF NOT EXISTS wipan_daily (
    date DATE NOT NULL, code VARCHAR(20), item VARCHAR(50), state_group VARCHAR(10),
    kg NUMERIC(14,1), amount NUMERIC(16,0)
);
CREATE TABLE IF NOT EXISTS slaughter_daily (
    date DATE PRIMARY KEY, cattle INTEGER, hanwoo INTEGER, dairy_cow INTEGER, beef_cattle INTEGER, pig INTEGER,
    chicken INTEGER, broiler INTEGER, samgye INTEGER, spent_hen INTEGER, native_chicken INTEGER, duck INTEGER
);
CREATE TABLE IF NOT EXISTS sst_daily (           -- 해역별 수온(℃)과 평년 대비 편차
    date DATE PRIMARY KEY,
    west_sst NUMERIC(6,3), west_anom NUMERIC(6,3), south_sst NUMERIC(6,3), south_anom NUMERIC(6,3),
    jeju_sst NUMERIC(6,3), jeju_anom NUMERIC(6,3), east_sst NUMERIC(6,3), east_anom NUMERIC(6,3),
    ecs_north_sst NUMERIC(6,3), ecs_north_anom NUMERIC(6,3)
);
CREATE TABLE IF NOT EXISTS disease_event (
    date DATE NOT NULL, disease_code VARCHAR(10), disease_name VARCHAR(50), species VARCHAR(50),
    region_code VARCHAR(10), heads INTEGER
);
CREATE INDEX IF NOT EXISTS idx_price_date ON price_daily(date);
CREATE INDEX IF NOT EXISTS idx_pred_target ON prediction(series_id, target_date);
-- forecast_latest.csv (가장 최근 날짜 기준 앞으로의 예측)도 prediction 테이블에 같은 형식으로 넣으면 됨 (actual_price 는 빈칸)
"""


def main():
    CLEAN.mkdir(parents=True, exist_ok=True)
    for f in (p_kamis, p_katsale, p_weather, p_wipan, p_sst, p_slaughter, p_disease):
        f()
    (CLEAN / "schema.sql").write_text(SCHEMA, encoding="utf-8")
    log("    → clean/schema.sql (PostgreSQL 테이블 정의)")
    (CLEAN / "preprocess_report.txt").write_text("\n".join(REPORT) + "\n", encoding="utf-8")
    print(f"\n완료. 점검 내용은 {CLEAN / 'preprocess_report.txt'}")


if __name__ == "__main__":
    main()
