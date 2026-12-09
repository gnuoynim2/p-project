"""
학습 표 만들기 (version_4): 전처리된 표(data/clean/) → 학습 표

  python build_dataset.py                       # 기본: 농산물 도매가 정답 → data/train_wholesale.csv.gz
  python build_dataset.py --target retail       # (예전 방식) 소매가 정답 → data/train_retail.csv.gz
  python build_dataset.py --wipan-lag 35        # 위판 자료를 35일 늦게 안다고 가정 (수산 모델 때 사용)

version_4 바뀐 점 (단기 신호 특징 7개 추가 — 최근 며칠의 움직임)
  - 도매가 자체  ret1(어제 대비), ret3(3일 전 대비), ma7_gap(7일 평균과의 차이), vol7(7일 변동성)
  - 가락시장     q3_gap(최근 3일 반입량 ÷ 28일 평균 하루 반입량 − 1)
                 kprice3_gap28(최근 3일 정산 단가 ÷ 28일 정산 단가 − 1), kprice3_ret3(최근 3일 단가 ÷ 그 전 3일 단가 − 1)
  - 모두 비율·변화율이라 품목마다 다른 가격 크기와 무관. 기존 특징은 그대로 → 학습 표 75열 → 82열
  - train_model.py 의 USE_SHORT = False 로 두면 이 7개를 빼고 학습 (= version_3 과 같은 특징)

version_2 바뀐 점 (배추·무 같은 '제철' 시계열의 품종 전환 처리)
  - 과거 가격 특징(변화율·이동평균·변동성)은 품종이 바뀐 날의 '새 ÷ 옛 품종' 가격 비율로 과거 수준을 맞춰 계산
    → 품종이 바뀌어서 생기는 가짜 급등락을 특징에서 제거 (clean/season_switch.csv 사용)
  - 오늘과 h일 뒤의 품종이 다르면 그 정답은 비움 → 품종 전환을 건너뛰는 예측은 학습·평가에서 제외
  - 화면·DB의 가격(price)은 실제 가격 그대로

version_1 내용 (이전 소매가 기준 버전에서 바뀐 점)
  - 정답 = KAMIS 도매가 (kg당으로 환산, 단위가 kg이 아닌 6개 품목은 원래 단위). 농산물(채소·과일·식량·특용)만.
  - 소매가는 특징으로만 사용 (o_ = 반대쪽 시장 가격: 1·4주 변화율, 소매/도매 비율의 변화)
  - 가락시장 정산 단가(kprice7)와 도매가의 비율 특징 추가 (kp_ratio, kp_ratio_chg28)
  - 정답 기간: 1·2·3·4·5·6·7·14·21·28일 뒤. 그날 실제 가격이 있을 때만 정답 (주말·휴일은 빈칸 = 평일만 예측)

읽는 표 (data/clean/, preprocess.py 결과)
  필수  series.csv, price_daily.csv, katsale_daily.csv, katsale_origin_daily.csv, weather_daily.csv
  선택  wipan_daily.csv, sst_daily.csv, slaughter_daily.csv, disease_event.csv  (농산물 학습엔 안 씀)

결과 (data/)
  train_wholesale.csv.gz  학습 표: 도매가가 있는 날 × 시계열 한 줄, series_id + 특징 + 정답 y1~y28
  series_list_wholesale.csv  시계열 목록: series_id·품목·단위(price_unit)·기간·정산정보 연결 여부
  item_map_used.csv       KAMIS 품목 ↔ 정산정보 품목 대응표 (검토용)

원칙
  - 모든 특징은 그날(t)까지의 값만 사용. 정답만 미래 값.
  - 빈칸은 채우지 않음(NaN). 정답도 그날 가격이 없으면 빈칸 (다음 날 값으로 대신하지 않음).
"""
import argparse
import re
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
CLEAN = DATA / "clean"
UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g|개|포기|접)")

# ── KAMIS 품목 → 정산정보 중분류(mcls), 필요하면 소분류(scls) 키워드 ──────────────────────
MCLS = {  # 이름이 다르거나 일부만 맞는 것. 나머지는 같은 이름이면 자동 연결
    "깐마늘(국산)": "마늘", "붉은고추": "홍고추", "브로콜리": "브로콜리(녹색꽃양배추)",
    "피망": "피망(단고추)", "참다래": "참다래(키위)", "키위": "참다래(키위)", "알배기배추": "얼갈이배추",
    "파": None, "호박": "호박", "풋고추": None,
}
SERIES_RULES = {  # (KAMIS 품목, 시계열 이름) → (중분류, 소분류에 들어갈 글자들 / None = 중분류 전체)
    ("파", "대파"): ("대파", None), ("파", "쪽파"): ("쪽파", None),
    ("호박", "애호박"): ("호박", ["애호박"]), ("호박", "쥬키니"): ("호박", ["쥬키니"]),
    ("오이", "가시계통"): ("오이", ["가시"]), ("오이", "다다기계통"): ("오이", ["다다기"]), ("오이", "취청"): ("오이", ["취청"]),
    ("풋고추", "꽈리고추"): ("꽈리고추", None), ("풋고추", "청양고추"): ("풋고추", ["청양"]),
    ("풋고추", "오이맛고추"): ("풋고추", ["오이고추"]), ("풋고추", "풋고추(녹광)"): ("풋고추", ["녹광"]),
    ("알배기배추", "알배기배추"): ("얼갈이배추", ["알배기"]), ("키위", "골드"): ("참다래(키위)", ["골드"]),
    ("깐마늘(국산)", "깐마늘(국산)"): ("마늘", ["난지", "한지", "마늘(일반)"]),
    ("느타리버섯", "애느타리버섯"): ("애느타리버섯", None),
    ("풋고추", "풋고추(녹광 등)"): ("풋고추", ["녹광", "청초"]),
    ("감자", "대지마"): ("감자", ["대지"]),
    ("배추", "제철"): ("배추", ["가을", "월동", "봄배추", "고랭지", "저장배추", "(빈칸)"]),   # 쌈배추·우거지 제외, 소분류 빈칸(=일반) 포함
    ("무", "제철"): ("무", ["가을", "월동", "봄무", "고랭지", "저장무", "(빈칸)"]),       # 다발무·무말랭이 제외
    ("사과", "쓰가루(아오리)"): ("사과", ["쓰가루", "아오리"]),
}
NO_KATSALE = {"축산물", "수산물"}

# 시도 → ASOS 관측소 (asos_stations.csv 의 30곳)
SIDO_STN = {
    "수도권": ["108", "119", "203"], "강원": ["100", "216", "101", "105", "114"], "충북": ["131", "221"],
    "충남": ["232", "236", "129"], "전북": ["146", "245"], "전남": ["156", "165", "261", "262", "174"],
    "경북": ["136", "278", "281", "143"], "경남": ["192", "288", "155"], "제주": ["184", "189", "188"],
}
# 설·추석 당일 (특일 API 받기 전 임시)
SEOL = ["2016-02-08", "2017-01-28", "2018-02-16", "2019-02-05", "2020-01-25", "2021-02-12", "2022-02-01",
        "2023-01-22", "2024-02-10", "2025-01-29", "2026-02-17", "2027-02-07"]
CHUSEOK = ["2016-09-15", "2017-10-04", "2018-09-24", "2019-09-13", "2020-10-01", "2021-09-21", "2022-09-10",
           "2023-09-29", "2024-09-17", "2025-10-06", "2026-09-25", "2027-09-15"]
HORIZONS = [1, 2, 3, 4, 5, 6, 7, 14, 21, 28]
GROUP = {"채소류": "농산", "과일류": "농산", "식량작물": "농산", "특용작물": "농산", "축산물": "축산", "수산물": "수산"}

# ── 수산·축산 추가 자료 대응표 ─────────────────────────────────────
# KAMIS 수산 품목 → 위판 품종(수산물표준코드명). 상태(활어·선어·냉동…)는 모두 합침
WIPAN_ITEMS = {
    "갈치": ["갈치류"], "고등어": ["고등어"], "고등어필렛": ["고등어"], "조기": ["참조기"],
    "물오징어": ["살오징어", "오징어류"], "마른오징어": ["살오징어", "오징어류"], "꽃게": ["꽃게"],
    "굴": ["굴(참굴)"], "김": ["김", "김류"], "마른멸치": ["멸치"], "멸치액젓": ["멸치"], "마른미역": ["미역"],
    "건다시마": ["다시마"], "바지락": ["바지락"], "홍합": ["홍합(섭조개)"], "꼬막": ["꼬막", "새꼬막(피조개)"],
    "가리비": ["가리비류"], "낙지": ["낙지"], "명태": ["명태"], "삼치": ["삼치"], "전어": ["전어"],
    "전복": ["전복", "전복류"], "새우젓": ["새우젓"],
}   # 수입조기·꽁치(수입)·흰다리새우(수입)·천일염은 국내 위판과 관계가 약해 연결 안 함
# KAMIS 축산 품목 → 도축 두수 열 (slaughter_daily.csv)
SLAUGHTER_COLS = {   # clean/slaughter_daily.csv 의 열 이름
    "소": ["cattle"], "수입 소고기": ["cattle"], "돼지": ["pig"], "수입 돼지고기": ["pig"],
    "닭": ["broiler"], "계란": ["spent_hen"], "우유": ["dairy_cow"],
}
# 가축 전염병: 이름 통일 후 4가지만 사용 (결핵·브루셀라·낭충봉아부패병 등은 제외)
DISEASES = ["ai", "asf", "fmd", "lsd"]   # 조류인플루엔자, 아프리카돼지열병, 구제역, 럼피스킨 (결핵·브루셀라 등은 제외)
SST_REGIONS = ["west", "south", "jeju", "east", "ecs_north"]
# 국산 ↔ 수입 짝 (같은 품목 안의 '수입' 시계열은 자동으로 짝지음, 아래는 품목 이름이 다른 경우)
PAIR_ITEMS = [("소", "수입 소고기"), ("돼지", "수입 돼지고기"), ("조기", "수입조기")]


# ── 공통 ───────────────────────────────────────────────────────────────
def unit_parts(unit):
    out = {}
    for q, b in UNIT_RE.findall(str(unit)):
        q = float(q)
        if b == "kg":
            q, b = q * 1000, "g"
        out.setdefault(b, q)
    return out


def kg_of(unit):
    """'10kg', '500g', '10kg(그물망 3포기)' → kg. '50개', '1접' 처럼 무게가 없으면 None."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(kg|g)(?![a-z])", str(unit))
    if not m:
        return None
    return float(m.group(1)) * (1 if m.group(2) == "kg" else 0.001)


def factor(retail_unit, wholesale_unit):
    r, w = unit_parts(retail_unit), unit_parts(wholesale_unit)
    for b in ("포기", "개", "접", "g"):
        if b in r and b in w and w[b]:
            return r[b] / w[b]
    return None


# ── 1. KAMIS → 일별 시계열 ─────────────────────────────────────────────
def kamis_series():
    """clean/series.csv + clean/price_daily.csv → 시계열별 일별 가격 (0원·중복·축산 도매는 이미 제거됨)."""
    sr = pd.read_csv(CLEAN / "series.csv")
    p = pd.read_csv(CLEAN / "price_daily.csv", parse_dates=["date"])
    d = p.drop(columns="unit").merge(sr, on="series_id")
    d = d.rename(columns={"market": "cls", "series_name": "series"})
    return d[["series_id", "date", "cls", "category", "item_name", "series", "sid", "unit", "price", "kind_used", "rank_used"]]


# ── 2. 정산정보 ──────────────────────────────────────────────────────────
def katsale_tables():
    it = pd.read_csv(CLEAN / "katsale_daily.csv", dtype={"lcls": str, "mcls": str, "scls": str}, keep_default_na=False)
    it["date"] = pd.to_datetime(it["date"])
    it = it.rename(columns={"qty_kg": "qty"})
    og = pd.read_csv(CLEAN / "katsale_origin_daily.csv", dtype={"lcls": str, "mcls": str}, keep_default_na=False)
    og["date"] = pd.to_datetime(og["date"])
    og = og.rename(columns={"qty_kg": "qty", "region_group": "grp"})
    return it, og


def map_series(series_df, it):
    mcls_all = set(it["mcls"])
    big = it.groupby(["mcls", "scls"])["qty"].sum()
    scls_of = {m: set(g.index.get_level_values(1)) for m, g in big[big > 1e5].groupby(level=0)}
    rows = []
    for (cat, item, series), _ in series_df.groupby(["category", "item_name", "series"]):
        rule = SERIES_RULES.get((item, series))
        if cat in NO_KATSALE:
            m, kw, how = None, None, "정산정보 없음(축산·수산)"
        elif rule:
            m, kw = rule
            how = "수동 규칙"
        else:
            m = MCLS.get(item, item)
            kw, how = None, "이름 같음" if m == item else "수동 이름"
            if m not in mcls_all:
                m, how = None, "연결 안 됨"
            else:   # 품종 이름이 정산정보 소분류에 있으면 그 소분류만 (예: 사과 후지, 포도 거봉, 감자 수미)
                key = series.split("(")[0].strip()
                if key and key not in (item, "기타") and any(key in v for v in scls_of.get(m, ())):
                    kw, how = [key], how + " + 소분류 자동"
        if m is not None and m not in mcls_all:
            m, how = None, "연결 안 됨(이름 확인)"
        rows.append({"item_name": item, "series": series, "category": cat, "mcls": m,
                     "scls_keywords": "|".join(kw) if kw else "", "how": how})
    return pd.DataFrame(rows)


# ── 3. 날씨 ────────────────────────────────────────────────────────────
def weather_by_group():
    w = pd.read_csv(CLEAN / "weather_daily.csv", parse_dates=["date"])
    w = w.rename(columns={"region_group": "grp", "temp_avg": "avgTa", "temp_min": "minTa", "temp_max": "maxTa",
                          "rain_mm": "sumRn", "sunshine_hr": "sumSsHr", "snow_cm": "ddMes", "humidity": "avgRhm",
                          "wind_max": "maxWs", "frost_share": "frost", "cold_share": "cold", "heat_share": "heat",
                          "heavy_rain_share": "heavy"})
    gd = w.set_index(["grp", "date"]).sort_index()
    out = []
    for g, x in gd.groupby(level=0):          # 그룹별 이동창 (그날까지)
        x = x.droplevel(0).asfreq("D")
        f = pd.DataFrame(index=x.index)
        f["t7"] = x["avgTa"].rolling(7, min_periods=5).mean()
        f["tmin28"] = x["minTa"].rolling(28, min_periods=20).mean()
        f["tmax28"] = x["maxTa"].rolling(28, min_periods=20).mean()
        f["rain14"] = x["sumRn"].rolling(14, min_periods=10).sum()
        f["rain28"] = x["sumRn"].rolling(28, min_periods=20).sum()
        f["sun28"] = x["sumSsHr"].rolling(28, min_periods=20).sum()
        f["snow28"] = x["ddMes"].rolling(28, min_periods=20).max()
        f["frost28"] = x["frost"].rolling(28, min_periods=20).sum()
        f["cold28"] = x["cold"].rolling(28, min_periods=20).sum()
        f["heat28"] = x["heat"].rolling(28, min_periods=20).sum()
        f["heavy28"] = x["heavy"].rolling(28, min_periods=20).sum()
        f["wind14"] = x["maxWs"].rolling(14, min_periods=10).max()
        # 평년 대비: 같은 달·일의 '그 이전 해들' 평균과의 차이 (미래 해 안 씀)
        doy = f.index.day_of_year
        for c in ("t7", "rain28", "sun28"):
            past = f[c].groupby(doy).transform(lambda s: s.shift(1).expanding().mean())
            f[c + "_anom"] = f[c] - past
        f["grp"] = g
        out.append(f.reset_index().rename(columns={"index": "date"}))
    return pd.concat(out)


# ── 4. 특징 만들기 ───────────────────────────────────────────────────────
def asof(s, idx, lag):
    """idx 날짜마다 (날짜 - lag) 시점에 알 수 있었던 가장 최근 값 (최대 7일 전까지)."""
    full = s.reindex(pd.date_range(s.index.min(), idx.max())).ffill(limit=7)
    return full.reindex(idx - pd.Timedelta(days=lag)).to_numpy()


def ahead(s, idx, h):
    """정답: 정확히 t+h 일의 가격. 그날 가격이 없으면(주말·휴일·미조사) 빈칸."""
    return s.reindex(idx + pd.Timedelta(days=h)).to_numpy()


def calendar(idx):
    c = pd.DataFrame(index=idx)
    c["month"], c["dow"] = idx.month, idx.day_of_week
    doy = idx.day_of_year
    c["doy_sin"], c["doy_cos"] = np.sin(2 * np.pi * doy / 365.25), np.cos(2 * np.pi * doy / 365.25)
    for name, days in (("seol", SEOL), ("chuseok", CHUSEOK)):
        hs = pd.to_datetime(days).to_numpy()
        pos = np.searchsorted(hs, idx.to_numpy())
        nxt = hs[np.minimum(pos, len(hs) - 1)]
        c[f"days_to_{name}"] = (nxt - idx.to_numpy()).astype("timedelta64[D]").astype(float)
    md = idx.month * 100 + idx.day
    c["kimjang"] = ((md >= 1110) & (md <= 1210)).astype(int)
    return c


# ── 5. 수산·축산 추가 자료 ──────────────────────────────────────────────────
def load_extras():
    ext = {}
    p = CLEAN / "wipan_daily.csv"
    if p.exists():
        w = pd.read_csv(p, dtype={"code": str}, parse_dates=["date"])
        w = w.rename(columns={"state_group": "st"})
        ext["wipan"] = w
        print(f"    위판: {len(w):,}행 · {w['date'].min():%Y-%m-%d} ~ {w['date'].max():%Y-%m-%d}")
    else:
        print("    위판: clean/wipan_daily.csv 없음 → 생략")

    p = CLEAN / "sst_daily.csv"
    if p.exists():
        x = pd.read_csv(p, parse_dates=["date"]).set_index("date").sort_index().asfreq("D")
        f = pd.DataFrame(index=x.index)
        for r in SST_REGIONS:
            if f"{r}_anom" not in x:
                continue
            a = x[f"{r}_anom"]
            a28 = a.rolling(28, min_periods=20).mean()
            f[f"sst_{r}_a28"] = a28
            f[f"sst_{r}_a28_l28"] = a28.shift(28)          # 4주 전 수온 편차 (영향이 늦게 나타나는 것 반영)
            f[f"sst_{r}_a28_l56"] = a28.shift(56)          # 8주 전
            f[f"sst_{r}_hot28"] = (a >= 1.0).astype(float).where(a.notna()).rolling(28, min_periods=20).sum()  # 평년보다 1℃ 이상 높은 날 수
        ext["sst"] = f
        print(f"    수온: {x.index.min():%Y-%m-%d} ~ {x.index.max():%Y-%m-%d}")
    else:
        print("    수온: clean/sst_daily.csv 없음 → 생략")

    p = CLEAN / "slaughter_daily.csv"
    if p.exists():
        x = pd.read_csv(p, parse_dates=["date"]).set_index("date").sort_index().asfreq("D")
        ext["slaughter"] = x
        print(f"    도축: {x.index.min():%Y-%m-%d} ~ {x.index.max():%Y-%m-%d}")
    else:
        print("    도축: clean/slaughter_daily.csv 없음 → 생략")

    p = CLEAN / "disease_event.csv"
    if p.exists():
        d = pd.read_csv(p, parse_dates=["date"])
        rng = pd.date_range("2015-10-01", d["date"].max())
        f = pd.DataFrame(index=rng)
        for k in DISEASES:
            x = d[d["disease_code"] == k]
            cnt = x.groupby("date").size().reindex(rng, fill_value=0).astype(float)
            hd = x.groupby("date")["heads"].sum().reindex(rng, fill_value=0)
            f[f"dz_{k}_28"] = cnt.rolling(28).sum()          # 지난 28일 발생 건수
            f[f"dz_{k}_90"] = cnt.rolling(90).sum()          # 지난 90일 발생 건수
            f[f"dz_{k}_heads28"] = np.log1p(hd.rolling(28).sum())
        ext["disease"] = f
        print(f"    전염병: {d['date'].min():%Y-%m-%d} ~ {d['date'].max():%Y-%m-%d}")
    else:
        print("    전염병: clean/disease_event.csv 없음 → 생략")
    return ext


def wipan_features(w, names, lag):
    """위판 품종(들)의 물량·단가 변화. 위판 자료에 아예 없는 날(빠진 날)은 NaN, 있는 날 중 거래 없는 품종은 0."""
    x = w[w["item"].isin(names)]
    if x.empty:
        return None
    all_days = pd.DatetimeIndex(sorted(w["date"].unique()))
    rng = pd.date_range(all_days.min(), all_days.max())
    dq = x.groupby("date")[["kg", "amount"]].sum().reindex(all_days, fill_value=0).reindex(rng)
    fresh = x[x["st"].isin(["활", "선어"])].groupby("date")["kg"].sum().reindex(all_days, fill_value=0).reindex(rng)
    q7 = dq["kg"].rolling(7, min_periods=4).sum()
    q28 = dq["kg"].rolling(28, min_periods=16).sum()
    a7 = dq["amount"].rolling(7, min_periods=4).sum()
    a28 = dq["amount"].rolling(28, min_periods=16).sum()
    p7 = (a7 / q7).where(q7 > 0)
    p28 = (a28 / q28).where(q28 > 0)
    f = pd.DataFrame({
        "wp_q7": q7,                                   # 크기 자체 (학습에서는 뺌)
        "wp_price7": p7,                               # 원/kg (학습에서는 뺌)
        "wp_q7_chg": q7 / q7.shift(7) - 1,             # 지난주 대비 물량
        "wp_q28_yoy": q28 / q28.shift(364) - 1,        # 작년 같은 때 대비 물량
        "wp_price7_ret7": p7 / p7.shift(7) - 1,        # 위판 단가 1주 변화
        "wp_price7_ret28": p7 / p7.shift(28) - 1,      # 위판 단가 4주 변화
        "wp_price28_yoy": p28 / p28.shift(364) - 1,    # 위판 단가 작년 대비
        "wp_fresh_share28": fresh.rolling(28, min_periods=16).sum() / q28,   # 활어·선어 비중
    }).replace([np.inf, -np.inf], np.nan)
    if lag:
        f = f.shift(lag)       # 공개가 늦는 자료: lag일 전 값까지만 안다고 가정
    return f


def slaughter_features(x, cols):
    s = x[cols].sum(axis=1)
    s7, s28 = s.rolling(7).sum(), s.rolling(28).sum()
    return pd.DataFrame({
        "sl_7_chg": s7 / s7.shift(7) - 1,
        "sl_28_chg": s28 / s28.shift(28) - 1,
        "sl_28_yoy": s28 / s28.shift(364) - 1,
    }).replace([np.inf, -np.inf], np.nan)


def make_pairs(ret):
    """시계열마다 '반대쪽(국산↔수입)' 시계열 하나를 정함. 같은 부위(예: 삼겹살↔삼겹살)가 있으면 그것, 없으면 자료가 가장 긴 것."""
    rows = ret[ret["price"] > 0].groupby(["item_name", "sid"]).size().rename("n").reset_index()
    part = lambda sid: sid.split("|", 1)[1].split("/")[0].split("(")[0].strip()

    def pick(sid, cands):
        same = cands[cands["sid"].map(part) == part(sid)]
        c = same if len(same) else cands
        return c.sort_values("n").iat[-1, 1]

    pairs = {}
    for item, g in rows.groupby("item_name"):
        imp = g[g["sid"].str.contains("수입")]
        dom = g[~g["sid"].str.contains("수입")]
        if len(imp) and len(dom):
            for s in dom["sid"]:
                pairs[s] = pick(s, imp)
            for s in imp["sid"]:
                pairs[s] = pick(s, dom)
    for d_item, i_item in PAIR_ITEMS:
        dom, imp = rows[rows["item_name"] == d_item], rows[rows["item_name"] == i_item]
        if len(dom) and len(imp):
            for s in dom["sid"]:
                pairs.setdefault(s, pick(s, imp))
            for s in imp["sid"]:
                pairs.setdefault(s, pick(s, dom))
    return pairs


def build(wipan_lag=0, target="wholesale", frozen=None, save=True):
    """frozen: 학습 때 정한 구조(kg 환산·정산정보 연결·짝 품목·거래 적어 제외한 품목)를 그대로 쓸 때 (predict_today.py)
       save=False: 파일로 저장하지 않고 (학습 표, 구조) 를 돌려줌"""
    print(f"1/6 KAMIS 시계열 정리 (정답: {'도매가, 농산물' if target == 'wholesale' else '소매가, 전 부류'})")
    k = kamis_series()
    k["group"] = k["category"].map(GROUP)
    ret, whs = k[k["cls"] == "소매"], k[k["cls"] == "도매"]
    if target == "wholesale":
        tgt, aux = whs[whs["group"] == "농산"].copy(), ret
        kg = {sid: kg_of(u) for sid, u in tgt.groupby("sid")["unit"].agg(lambda u: u.mode().iat[0]).items()}
        if frozen is not None:                    # 학습 때의 kg 환산을 그대로 (단위 최빈값이 바뀌어도 고정)
            kg = {sid: frozen["kg"].get(sid, v) for sid, v in kg.items()}
        tgt["kg"] = tgt["sid"].map(kg)
        conv = tgt["kg"].notna()
        tgt.loc[conv, "price"] = tgt.loc[conv, "price"] / tgt.loc[conv, "kg"]     # kg당 가격
        tgt["price_unit"] = np.where(conv, "원/kg", "원/" + tgt["unit"].astype(str))
        no_kg = sorted(tgt.loc[~conv, "sid"].unique())
        print(f"    정답 시계열 {tgt['sid'].nunique()}개 (kg당 환산 {tgt.loc[conv, 'sid'].nunique()}개, 원래 단위 {len(no_kg)}개: {', '.join(no_kg)})")
    else:
        tgt, aux = ret.copy(), whs
        tgt["price_unit"] = "원/" + tgt["unit"].astype(str)
        print(f"    정답 시계열 {tgt['sid'].nunique()}개")
    tag = "wholesale" if target == "wholesale" else "retail"

    print("2/6 정산정보 읽기·품목 연결")
    it, og = katsale_tables()
    it_last, og_last = it["date"].max(), og["date"].max()
    if frozen is not None:                        # 학습 때의 품목 연결을 그대로
        mp = pd.DataFrame(frozen["item_map"], columns=["item_name", "series", "category", "mcls", "scls_keywords", "how"])
        mp["scls_keywords"] = mp["scls_keywords"].fillna("")
    else:
        mp = map_series(tgt, it)
    if save:
        mp.to_csv(DATA / "item_map_used.csv", index=False, encoding="utf-8-sig")
    print(f"    연결됨 {mp['mcls'].notna().sum()} / {len(mp)}  → data/item_map_used.csv 에서 확인")

    print("3/6 날씨 이동창 계산")
    wg = weather_by_group()
    wcols = [c for c in wg.columns if c not in ("date", "grp")]
    w_nat = wg.groupby("date")[wcols].mean()                     # 전국 평균 날씨
    wg_idx = wg.set_index(["grp", "date"])

    # 품목(중분류)별 산지 비중 (지난 28일 물량 기준)
    og_dom = og[~og["grp"].isin(["미상", "수입"])]
    share = og_dom.groupby(["mcls", "grp", "date"])["qty"].sum()

    print("4/6 수산·축산 추가 자료 읽기")
    ext = load_extras()
    pairs = dict(frozen["pairs"]) if frozen is not None else make_pairs(tgt)
    excluded = []
    pser = {sid: g[g["price"] > 0].set_index("date")["price"].sort_index() for sid, g in tgt.groupby("sid")}   # 가격 0(미조사)은 짝 계산에서 제외
    sw_path = CLEAN / "season_switch.csv"
    switches = pd.read_csv(sw_path, parse_dates=["switch_date"]) if sw_path.exists() else pd.DataFrame()
    if len(switches):
        switches = switches[switches["market"] == ("도매" if target == "wholesale" else "소매")]
        print(f"    제철 품종 전환 {len(switches)}번 반영 ({', '.join(sorted(switches['sid'].unique()))})")
    else:
        print("    clean/season_switch.csv 없음 → 품종 전환 처리 생략 (preprocess.py 를 version_2 로 다시 실행하세요)")
    n_masked = 0
    wp_cache, ext_rows = {}, []

    print("5/6 시계열별 특징 만들기")
    out = []
    for sid, g in tgt.groupby("sid"):
        g = g.sort_values("date")
        s = g.set_index("date")["price"]
        idx = pd.DatetimeIndex(s.index)
        item, series, cat, unit = g["item_name"].iat[0], g["series"].iat[0], g["category"].iat[0], g["unit"].mode().iat[0]
        f = pd.DataFrame(index=idx)
        f["series_id"] = int(g["series_id"].iat[0])
        f["sid"], f["item_name"], f["series"], f["category"], f["unit"] = sid, item, series, cat, unit
        f["kind_used"] = g.set_index("date")["kind_used"]
        f["price_unit"] = g["price_unit"].iat[0]
        f["price"] = s
        # 품종 전환 보정: 전환일 이전 가격에 '새 ÷ 옛' 비율을 곱해 같은 품종 수준으로 맞춘 가격 (특징 계산 전용)
        sw = switches[switches["sid"] == sid].dropna(subset=["ratio"]) if len(switches) else switches
        s_adj = s.copy()
        for _, r in sw.iterrows():
            s_adj[s_adj.index < r["switch_date"]] *= r["ratio"]
        for lag in (1, 7, 14, 28, 91, 364):
            f[f"p_lag{lag}"] = asof(s_adj, idx, lag)
        for lag in (7, 28):
            f[f"ret{lag}"] = s_adj / f[f"p_lag{lag}"] - 1
        f["yoy"] = s_adj / f["p_lag364"] - 1
        f["ma28_gap"] = s_adj / s_adj.rolling("28D").mean().reindex(idx) - 1
        f["vol28"] = s_adj.pct_change().rolling("28D").std().reindex(idx)
        # version_4: 단기 신호 (최근 며칠의 움직임)
        f["ret1"] = s_adj / asof(s_adj, idx, 1) - 1                  # 직전 조사일(최대 7일 전) 대비
        f["ret3"] = s_adj / asof(s_adj, idx, 3) - 1
        f["ma7_gap"] = s_adj / s_adj.rolling("7D").mean().reindex(idx) - 1
        f["vol7"] = s_adj.pct_change().rolling("7D").std().reindex(idx)

        # 반대쪽 시장 가격 (정답이 도매면 소매, 소매면 도매) — 같은 품목·품종, 없으면 품목 평균
        oc = aux[aux["item_name"] == item]
        same = oc[oc["series"] == series]
        oc = same if len(same) else oc
        if len(oc):
            ou = oc["unit"].mode().iat[0]
            oc = oc[oc["unit"] == ou]
            os_ = oc.groupby("date")["price"].mean()
            f["o_price_raw"] = asof(os_, idx, 0)
            for lag in (7, 28):
                f[f"o_ret{lag}"] = f["o_price_raw"] / asof(os_, idx, lag) - 1
            f["o_ratio"] = f["o_price_raw"] / f["price"]                       # 단위가 달라 크기는 품목마다 다름
            f["o_ratio_chg28"] = f["o_ratio"] / (asof(os_, idx, 28) / f["p_lag28"]) - 1   # 비율의 4주 변화 (단위와 무관)

        # 정산정보 물량
        m = mp[(mp["item_name"] == item) & (mp["series"] == series)].iloc[0]
        if pd.notna(m["mcls"]):
            x = it[it["mcls"] == m["mcls"]]
            if m["scls_keywords"]:
                kws = m["scls_keywords"].split("|")
                x = x[x["scls"].apply(lambda v: any((v.strip() == "") if kw == "(빈칸)" else (kw in v) for kw in kws))]
            dq = x.groupby("date")[["qty", "amount"]].sum().asfreq("D", fill_value=0)
            if frozen is not None and len(dq):   # 매일 예측: 마지막 거래 뒤 기준일까지 0 (학습 표에서 비수확기 공백이 0으로 채워진 것과 같게)
                end = it_last
                if end > dq.index.max():
                    dq = dq.reindex(pd.date_range(dq.index.min(), end), fill_value=0)
            imp = x[x["scls"].str.contains("수입")].groupby("date")["qty"].sum().reindex(dq.index, fill_value=0)
            q7, q28 = dq["qty"].rolling(7).sum(), dq["qty"].rolling(28).sum()
            a7 = dq["amount"].rolling(7).sum()
            q3, a3, a28 = dq["qty"].rolling(3).sum(), dq["amount"].rolling(3).sum(), dq["amount"].rolling(28).sum()
            q3 = q3.where(q3 >= 0)                       # 정정 거래로 합계가 음수가 되는 날은 빈칸
            kprice3 = (a3 / q3).where((q3 > 0) & (a3 > 0))
            kprice28 = (a28 / q28).where((q28 > 0) & (a28 > 0))
            feat = pd.DataFrame({"q7": q7, "q28": q28, "q7_chg": q7 / q7.shift(7) - 1,
                                 "q28_yoy": q28 / q28.shift(364) - 1, "kprice7": a7 / q7,
                                 "import_share28": imp.rolling(28).sum() / q28})
            feat["kprice7_ret28"] = feat["kprice7"] / feat["kprice7"].shift(28) - 1
            feat["kprice7_ret7"] = feat["kprice7"] / feat["kprice7"].shift(7) - 1
            # version_4: 가락시장 단기 신호 (최근 3일)
            feat["q3_gap"] = ((q3 / 3) / (q28 / 28)).where(q28 > 0) - 1  # 최근 3일 반입량이 평소보다 많은지
            feat["kprice3_gap28"] = kprice3 / kprice28 - 1              # 최근 3일 단가가 28일 단가보다 높은지
            feat["kprice3_ret3"] = kprice3 / kprice3.shift(3) - 1       # 최근 3일 단가 ÷ 그 전 3일 단가
            feat = feat.replace([np.inf, -np.inf], np.nan)
            zero = (q7.reindex(idx).dropna() == 0).mean()
            if (f"{item}|{series}" in frozen["excluded"]) if frozen is not None else (zero > 0.5):
                excluded.append(f"{item}|{series}")        # 가락시장 거래가 거의 없는 품목(녹두·호두 등)은 물량 특징을 쓰지 않음
                mp.loc[(mp["item_name"] == item) & (mp["series"] == series), "how"] += f" → 거래 적음(물량 0인 날 {zero:.0%}), 제외"
                m = m.copy(); m["mcls"] = np.nan
            else:
                f = f.join(feat.reindex(idx))
                f["kp_ratio"] = f["price"] / f["kprice7"]                            # KAMIS 가격 ÷ 가락 정산 단가
                f["kp_ratio_chg28"] = f["kp_ratio"] / (f["p_lag28"] / feat["kprice7"].reindex(idx - pd.Timedelta(days=28)).to_numpy()) - 1
        if pd.notna(m["mcls"]):
            # 산지 비중 → 집중도, 산지 가중 날씨
            if m["mcls"] in share.index.get_level_values(0):
                sh = share.loc[m["mcls"]].unstack(level=0).asfreq("D", fill_value=0).fillna(0)
                if frozen is not None:            # 위와 같은 이유 (매일 예측 때만)
                    end = og_last
                    if end > sh.index.max():
                        sh = sh.reindex(pd.date_range(sh.index.min(), end), fill_value=0)
                sh28 = sh.rolling(28).sum()
                sh28 = sh28.div(sh28.sum(axis=1), axis=0)
                sh28 = sh28.reindex(idx)
                f["origin_hhi"] = (sh28 ** 2).sum(axis=1, min_count=1)
                f["origin_top_share"] = sh28.max(axis=1)
                for c in ("t7", "tmin28", "rain28", "sun28", "frost28", "cold28", "heat28", "heavy28", "t7_anom", "rain28_anom", "sun28_anom"):
                    acc = pd.Series(0.0, index=idx)
                    for grp in sh28.columns:
                        if grp in SIDO_STN:
                            v = wg_idx.loc[grp][c].reindex(idx)
                            acc = acc + sh28[grp].fillna(0) * v.fillna(0)
                    f[f"ow_{c}"] = acc.where(sh28.notna().any(axis=1))
        # ── 수산·축산·국산/수입 추가 특징 ──
        used = []
        if cat == "수산물" and "wipan" in ext and item in WIPAN_ITEMS:
            key = tuple(WIPAN_ITEMS[item])
            if key not in wp_cache:
                wp_cache[key] = wipan_features(ext["wipan"], list(key), wipan_lag)
            wf = wp_cache[key]
            if wf is not None:
                wfi = wf.reindex(idx)
                nz = wfi["wp_q7"].dropna()
                if len(nz) and (nz == 0).mean() > 0.5:
                    used.append(f"위판 {'+'.join(key)} → 거래 적어 제외")
                else:
                    f = f.join(wfi)
                    f["retail_wp_ratio"] = f["price"] / f["wp_price7"]
                    used.append(f"위판 {'+'.join(key)}")
        if cat == "수산물" and "sst" in ext:
            f = f.join(ext["sst"].reindex(idx))
            used.append("수온")
        if cat == "축산물" and "slaughter" in ext and item in SLAUGHTER_COLS:
            cols = [c for c in SLAUGHTER_COLS[item] if c in ext["slaughter"]]
            if cols:
                f = f.join(slaughter_features(ext["slaughter"], cols).reindex(idx))
                used.append(f"도축 {'+'.join(cols)}")
        if cat == "축산물" and "disease" in ext:
            f = f.join(ext["disease"].reindex(idx))
            used.append("전염병")
        if sid in pairs:
            ps = pser[pairs[sid]]
            other = asof(ps, idx, 0)
            f["pair_ratio"] = f["price"] / other
            f["pair_ratio_chg28"] = f["pair_ratio"] / (f["p_lag28"] / asof(ps, idx, 28)) - 1
            used.append(f"짝 {pairs[sid]}")
        ext_rows.append({"sid": sid, "category": cat, "item_name": item, "extra": " / ".join(used)})

        # 전국 평균 날씨 (모든 품목)
        f = f.join(w_nat[["t7", "rain28", "sun28", "frost28", "heat28", "t7_anom", "rain28_anom"]].add_prefix("nat_").reindex(idx))
        f = f.join(calendar(idx))
        kinds = g.set_index("date")["kind_used"]
        for h in HORIZONS:
            f[f"y{h}"] = ahead(s, idx, h)
            if len(sw):                               # 오늘과 h일 뒤 품종이 다르면 정답 비움
                kh = kinds.reindex(idx + pd.Timedelta(days=h)).to_numpy()
                cross = pd.notna(kh) & (kh != kinds.reindex(idx).to_numpy())
                n_masked += int((cross & pd.notna(f[f"y{h}"].to_numpy())).sum())
                f.loc[cross, f"y{h}"] = np.nan
        out.append(f.reset_index().rename(columns={"index": "date"}))

    em = pd.DataFrame(ext_rows)
    t = pd.concat(out, ignore_index=True)
    structure = {"kg": {k: (None if v is None or pd.isna(v) else float(v)) for k, v in kg.items()} if target == "wholesale" else {},
                 "item_map": mp.assign(how=mp["how"].str.replace(r" → 거래 적음.*$", "", regex=True))
                               .astype(object).where(mp.notna(), None).to_dict("records"),
                 "pairs": pairs, "excluded": sorted(excluded)}
    if not save:
        num = t.select_dtypes("float").columns
        t[num] = t[num].replace([np.inf, -np.inf], np.nan).round(5)
        return t, structure
    mp.to_csv(DATA / "item_map_used.csv", index=False, encoding="utf-8-sig")
    em.to_csv(DATA / "extra_map_used.csv", index=False, encoding="utf-8-sig")
    import json
    (DATA / f"structure_{tag}.json").write_text(json.dumps(structure, ensure_ascii=False, indent=1), encoding="utf-8")
    print("6/6 저장")
    num = t.select_dtypes("float").columns
    t[num] = t[num].replace([np.inf, -np.inf], np.nan).round(5)   # 0으로 나눈 값(무한대)은 빈칸으로
    t.to_csv(DATA / f"train_{tag}.csv.gz", index=False, encoding="utf-8-sig", compression="gzip")
    sl = (t.groupby(["series_id", "sid", "category", "item_name", "series", "unit", "price_unit"])
            .agg(first=("date", "min"), last=("date", "max"), rows=("date", "size"),
                 has_katsale=("q7", lambda v: v.notna().any()) if "q7" in t else ("date", "size"))
            .reset_index())
    sl = sl.merge(em[["sid", "extra"]], on="sid", how="left")
    sl.to_csv(DATA / f"series_list_{tag}.csv", index=False, encoding="utf-8-sig")
    print(f"    train_{tag}.csv.gz: {len(t):,}행 × {t.shape[1]}열, 시계열 {t['sid'].nunique()}개")
    for h in (1, 7, 14, 28):
        print(f"    정답 y{h} 있는 행 {t[f'y{h}'].notna().sum():,}개")
    print(f"    품종 전환을 건너뛰어 비운 정답 {n_masked:,}개 (모든 기간 합)")
    print(f"    정산정보 물량이 붙은 시계열 {int(sl['has_katsale'].sum()) if 'q7' in t else 0}개")
    for label, pre in (("위판", "wp_q7_chg"), ("수온", "sst_south_a28"), ("도축", "sl_28_chg"), ("전염병", "dz_ai_28"), ("국산/수입 짝", "pair_ratio")):
        n = t.loc[t[pre].notna(), "sid"].nunique() if pre in t else 0
        print(f"    {label} 특징이 붙은 시계열 {n}개")
    print("    → data/extra_map_used.csv 에서 품목별로 무엇이 붙었는지 확인")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="학습 표 만들기 version_4")
    ap.add_argument("--target", choices=["wholesale", "retail"], default="wholesale", help="정답: 도매가(농산물, 기본) / 소매가")
    ap.add_argument("--wipan-lag", type=int, default=0, help="위판 자료를 며칠 늦게 안다고 가정할지 (기본 0)")
    a = ap.parse_args()
    build(wipan_lag=a.wipan_lag, target=a.target)
