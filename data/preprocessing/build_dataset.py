"""
학습 표 만들기 (v0.2)
  KAMIS 가격 + aT 정산정보(가락) + 기상청 ASOS + 달력            (v0.1)
  + 수협 위판(수산) + 바다 수온(수산) + 도축 두수·가축 전염병(축산) + 국산/수입 가격 비율   (v0.2 추가)

  python build_dataset.py                  # data/ → data/train_daily.csv.gz
  python build_dataset.py --wipan-lag 35   # 위판 자료를 35일 늦게 안다고 가정 (공개 시점 반영 실험)

data/ 폴더에 필요한 파일
  필수  kamis_bydate.csv, katsale_items.csv, katsale_origin.csv, asos_daily.csv
  선택  wipan_daily.csv                      (수협 위판, 없으면 위판 특징 생략)
        sst_daily.csv                        (바다 수온 편차, 없으면 생략)
        slaughter_daily.csv                  (도축 두수, 없으면 생략)
        가축전염병_전체_2016_2026.csv          (이름이 '가축전염병'으로 시작하면 됨, 없으면 생략)
  ※ 사료원료 파일은 쓰지 않음

결과 (data/)
  series_list.csv      소매 시계열 목록: 품목·품종·단위·기간·어떤 자료가 붙었는지
  item_map_used.csv    KAMIS 품목 ↔ 정산정보 품목 대응표 (검토용)
  extra_map_used.csv   KAMIS 수산·축산 품목 ↔ 위판 품종 / 도축 축종 대응표 (검토용)
  train_daily.csv.gz   학습 표: 소매가가 있는 날 × 시계열 한 줄, 특징 + 정답(7·14·28일 뒤 소매가)

원칙
  - 모든 특징은 그날(t)까지의 값만 사용. 정답만 미래 값.
  - 빈칸은 채우지 않음(NaN). 자료가 시작되기 전·끝난 뒤도 NaN.
  - 축산 '도매'는 KAMIS가 소매와 같은 값을 줘서 제외.
  - v0.2에서 새로 붙는 특징 이름은 wp_ (위판), sst_ (수온), sl_ (도축), dz_ (전염병), pair_ (국산/수입 비율),
    retail_wp_ratio 로 시작 → 학습 때 '새 자료 있음/없음' 비교에 사용.
"""
import argparse
import re
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
SEASONS = {"봄", "여름(고랭지)", "고랭지", "가을", "월동"}
UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g|개|포기|접)")
# 등급처럼 '같은 물건의 품질'을 나타내는 값 → 시계열마다 하나만 고름(앞쪽 우선)
QUALITY = ["상품", "1+등급", "中", "M과", "중멸", "-", "1등급", "1++등급", "大", "L과", "대멸", "중품", "小", "S과", "세멸"]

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
SIDO_NORM = [("서울", "수도권"), ("경기", "수도권"), ("인천", "수도권"), ("강원", "강원"), ("충청북", "충북"), ("충북", "충북"),
             ("충청남", "충남"), ("충남", "충남"), ("대전", "충남"), ("세종", "충남"), ("전북", "전북"), ("전라북", "전북"),
             ("전남", "전남"), ("전라남", "전남"), ("광주", "전남"), ("경상북", "경북"), ("경북", "경북"), ("대구", "경북"),
             ("경상남", "경남"), ("경남", "경남"), ("부산", "경남"), ("울산", "경남"), ("제주", "제주")]
# 설·추석 당일 (특일 API 받기 전 임시)
SEOL = ["2016-02-08", "2017-01-28", "2018-02-16", "2019-02-05", "2020-01-25", "2021-02-12", "2022-02-01",
        "2023-01-22", "2024-02-10", "2025-01-29", "2026-02-17", "2027-02-07"]
CHUSEOK = ["2016-09-15", "2017-10-04", "2018-09-24", "2019-09-13", "2020-10-01", "2021-09-21", "2022-09-10",
           "2023-09-29", "2024-09-17", "2025-10-06", "2026-09-25", "2027-09-15"]
HORIZONS = [7, 14, 28]

# ── v0.2: 수산·축산 추가 자료 대응표 ─────────────────────────────────────
# KAMIS 수산 품목 → 위판 품종(수산물표준코드명). 상태(활어·선어·냉동…)는 모두 합침
WIPAN_ITEMS = {
    "갈치": ["갈치류"], "고등어": ["고등어"], "고등어필렛": ["고등어"], "조기": ["참조기"],
    "물오징어": ["살오징어", "오징어류"], "마른오징어": ["살오징어", "오징어류"], "꽃게": ["꽃게"],
    "굴": ["굴(참굴)"], "김": ["김", "김류"], "마른멸치": ["멸치"], "멸치액젓": ["멸치"], "마른미역": ["미역"],
    "건다시마": ["다시마"], "바지락": ["바지락"], "홍합": ["홍합(섭조개)"], "꼬막": ["꼬막", "새꼬막(피조개)"],
    "가리비": ["가리비류"], "낙지": ["낙지"], "명태": ["명태"], "삼치": ["삼치"], "전어": ["전어"],
    "전복": ["전복", "전복류"], "새우젓": ["새우젓"],
}   # 수입조기·꽁치(수입)·흰다리새우(수입)·천일염은 국내 위판과 관계가 약해 연결 안 함
WIPAN_STATE = {"활어": "활", "(활)": "활", "선어": "선어", "(냉장/신선)": "선어", "냉동": "냉동", "(냉동)": "냉동",
               "건어": "건", "(건)": "건"}   # 나머지(없음·가공·기타)는 '기타'
# KAMIS 축산 품목 → 도축 두수 열 (slaughter_daily.csv)
SLAUGHTER_COLS = {
    "소": ["포유_소계"], "수입 소고기": ["포유_소계"], "돼지": ["포유_돼지"], "수입 돼지고기": ["포유_돼지"],
    "닭": ["가금_닭_육계"], "계란": ["가금_닭_산란노계"], "우유": ["포유_젖소"],
}
# 가축 전염병: 이름 통일 후 4가지만 사용 (결핵·브루셀라·낭충봉아부패병 등은 제외)
DISEASES = {"ai": "고병원성조류인플루엔자", "asf": "아프리카돼지열병", "fmd": "구제역", "lsd": "럼피스킨병"}
SST_REGIONS = ["west", "south", "jeju", "east", "ecs_north"]
# 국산 ↔ 수입 짝 (같은 품목 안의 '수입' 시계열은 자동으로 짝지음, 아래는 품목 이름이 다른 경우)
PAIR_ITEMS = [("소", "수입 소고기"), ("돼지", "수입 돼지고기"), ("조기", "수입조기")]


# ── 공통 ───────────────────────────────────────────────────────────────
def label_of(kind, unit):
    kind, unit = str(kind), str(unit)
    suf = f"({unit})"
    return kind[: -len(suf)] if unit and kind.endswith(suf) else kind


def unit_parts(unit):
    out = {}
    for q, b in UNIT_RE.findall(str(unit)):
        q = float(q)
        if b == "kg":
            q, b = q * 1000, "g"
        out.setdefault(b, q)
    return out


def factor(retail_unit, wholesale_unit):
    r, w = unit_parts(retail_unit), unit_parts(wholesale_unit)
    for b in ("포기", "개", "접", "g"):
        if b in r and b in w and w[b]:
            return r[b] / w[b]
    return None


def norm_sido(s):
    s = str(s)
    for k, v in SIDO_NORM:
        if s.startswith(k):
            return v
    return "수입" if s not in ("미상", "", "nan") else "미상"


# ── 1. KAMIS → 일별 시계열 ─────────────────────────────────────────────
def kamis_series():
    d = pd.read_csv(DATA / "kamis_bydate.csv", dtype={"item_code": str, "kind_code": str, "rank_code": str})
    d["date"] = pd.to_datetime(d["date"])
    d = d[(d["date"] >= "2016-01-01") & d["price"].notna()]
    d = d[~((d["category"] == "축산물") & (d["cls"] == "도매"))]
    d = d.drop_duplicates(["date", "cls", "item_code", "kind_code", "rank_code"])
    d["label"] = [label_of(k, u) for k, u in zip(d["kind_name"], d["unit"])]
    d["rank"] = d["rank"].astype(str)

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
            g["month"] = g["date"].dt.month
            share = g.groupby(["label", "month"]).size().unstack(fill_value=0)
            share = share / share.sum(axis=0)
            g["score"] = [share.at[l, m] for l, m in zip(g["label"], g["month"])]
            g = g.sort_values("score", ascending=False).drop_duplicates(["date"])
            g["series"], g["kind_used"] = "제철", g["label"]
            g["unit"] = g["unit"].mode().iat[0]
            g = g.drop(columns=["month", "score"])
        else:
            g["series"], g["kind_used"] = g["label"], g["label"]
        keep.append(g)
    d = pd.concat(keep)
    d["sid"] = d["item_name"] + "|" + d["series"]
    return d[["date", "cls", "category", "item_name", "series", "sid", "unit", "price", "kind_used", "rank_used"]]


# ── 2. 정산정보 ──────────────────────────────────────────────────────────
def katsale_tables():
    it = pd.read_csv(DATA / "katsale_items.csv", dtype=str, keep_default_na=False)
    it["date"] = pd.to_datetime(it["date"])
    for c in ("qty", "amount"):
        it[c] = pd.to_numeric(it[c], errors="coerce").fillna(0)
    og = pd.read_csv(DATA / "katsale_origin.csv", dtype=str, keep_default_na=False)
    og["date"] = pd.to_datetime(og["date"])
    og["qty"] = pd.to_numeric(og["qty"], errors="coerce").fillna(0)
    og["grp"] = og["origin_sido"].map(norm_sido)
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
    w = pd.read_csv(DATA / "asos_daily.csv", dtype={"stn_id": str})
    w["date"] = pd.to_datetime(w["date"])
    for c in ("sumRn", "ddMes", "hr1MaxRn"):
        w[c] = w[c].fillna(0)                 # 빈칸 = 비·눈 없음
    w["frost"] = (w["minTa"] <= 0).astype(float)
    w["cold"] = (w["minTa"] <= -10).astype(float)
    w["heat"] = (w["maxTa"] >= 33).astype(float)
    w["heavy"] = (w["sumRn"] >= 80).astype(float)
    cols = ["avgTa", "minTa", "maxTa", "sumRn", "sumSsHr", "ddMes", "avgRhm", "maxWs", "frost", "cold", "heat", "heavy"]
    stn2grp = {s: g for g, ss in SIDO_STN.items() for s in ss}
    w["grp"] = w["stn_id"].map(stn2grp)
    gd = w.dropna(subset=["grp"]).groupby(["grp", "date"])[cols].mean().sort_index()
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
        doy = f.index.dayofyear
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
    """정답: t+h 일 또는 그 뒤 3일 안의 첫 관측값."""
    full = s.reindex(pd.date_range(s.index.min(), idx.max() + pd.Timedelta(days=h + 3))).bfill(limit=3)
    return full.reindex(idx + pd.Timedelta(days=h)).to_numpy()


def calendar(idx):
    c = pd.DataFrame(index=idx)
    c["month"], c["dow"] = idx.month, idx.dayofweek
    doy = idx.dayofyear
    c["doy_sin"], c["doy_cos"] = np.sin(2 * np.pi * doy / 365.25), np.cos(2 * np.pi * doy / 365.25)
    for name, days in (("seol", SEOL), ("chuseok", CHUSEOK)):
        hs = pd.to_datetime(days).to_numpy()
        pos = np.searchsorted(hs, idx.to_numpy())
        nxt = hs[np.minimum(pos, len(hs) - 1)]
        c[f"days_to_{name}"] = (nxt - idx.to_numpy()).astype("timedelta64[D]").astype(float)
    md = idx.month * 100 + idx.day
    c["kimjang"] = ((md >= 1110) & (md <= 1210)).astype(int)
    return c


# ── 5. v0.2 추가 자료 ──────────────────────────────────────────────────
def read_any(path, **kw):
    for enc in ("utf-8-sig", "cp949"):
        try:
            return pd.read_csv(path, encoding=enc, **kw)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"인코딩을 읽을 수 없음: {path}")


def daily_frame(df, start, end):
    """날짜별 값을 start~end 매일로 펼침. 범위 밖은 NaN (자료가 없던 기간을 0으로 착각하지 않도록)."""
    return df.reindex(pd.date_range(start, end))


def load_extras():
    ext = {}
    p = DATA / "wipan_daily.csv"
    if p.exists():
        w = read_any(p, dtype={"code": str})
        w["date"] = pd.to_datetime(w["date"])
        w["item"] = w["item"].astype(str).str.strip()
        w["st"] = w["state"].astype(str).str.strip().map(WIPAN_STATE).fillna("기타")
        for c in ("kg", "amount"):
            w[c] = pd.to_numeric(w[c], errors="coerce").fillna(0)
        ext["wipan"] = w
        print(f"    위판: {len(w):,}행 · {w['date'].min():%Y-%m-%d} ~ {w['date'].max():%Y-%m-%d}")
    else:
        print("    위판: wipan_daily.csv 없음 → 생략")

    p = DATA / "sst_daily.csv"
    if p.exists():
        x = read_any(p)
        x["date"] = pd.to_datetime(x["date"])
        x = x.set_index("date").sort_index().asfreq("D")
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
        print("    수온: sst_daily.csv 없음 → 생략")

    p = DATA / "slaughter_daily.csv"
    if p.exists():
        x = read_any(p)
        x["date"] = pd.to_datetime(x["date"])
        x = x.set_index("date").sort_index()
        x = daily_frame(x, x.index.min(), x.index.max()).fillna(0)   # 빈칸 = 그날 도축 없음(휴일)
        ext["slaughter"] = x
        print(f"    도축: {x.index.min():%Y-%m-%d} ~ {x.index.max():%Y-%m-%d}")
    else:
        print("    도축: slaughter_daily.csv 없음 → 생략")

    cand = sorted(DATA.glob("가축전염병*.csv"))
    if cand:
        d = read_any(cand[0], dtype=str)
        dcol = next(c for c in d.columns if "발생일자" in c)
        ncol = next(c for c in d.columns if "질병명" in c)
        hcol = next((c for c in d.columns if "두수" in c), None)
        d["date"] = pd.to_datetime(d[dcol], errors="coerce")
        d["name"] = d[ncol].astype(str).str.replace(" ", "", regex=False).replace({"가금티프스": "가금티푸스"})
        d["heads"] = pd.to_numeric(d[hcol], errors="coerce").fillna(0) if hcol else 0
        d = d.dropna(subset=["date"])
        rng = pd.date_range("2015-10-01", d["date"].max())
        f = pd.DataFrame(index=rng)
        for k, name in DISEASES.items():
            x = d[d["name"] == name]
            cnt = x.groupby("date").size().reindex(rng, fill_value=0).astype(float)
            hd = x.groupby("date")["heads"].sum().reindex(rng, fill_value=0)
            f[f"dz_{k}_28"] = cnt.rolling(28).sum()          # 지난 28일 발생 건수
            f[f"dz_{k}_90"] = cnt.rolling(90).sum()          # 지난 90일 발생 건수
            f[f"dz_{k}_heads28"] = np.log1p(hd.rolling(28).sum())
        ext["disease"] = f
        print(f"    전염병: {cand[0].name} · {d['date'].min():%Y-%m-%d} ~ {d['date'].max():%Y-%m-%d}")
    else:
        print("    전염병: 가축전염병*.csv 없음 → 생략")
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


def build(wipan_lag=0):
    print("1/6 KAMIS 시계열 정리")
    k = kamis_series()
    ret, whs = k[k["cls"] == "소매"], k[k["cls"] == "도매"]
    print(f"    소매 시계열 {ret['sid'].nunique()}개, 도매 시계열 {whs['sid'].nunique()}개")

    print("2/6 정산정보 읽기·품목 연결")
    it, og = katsale_tables()
    mp = map_series(ret, it)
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

    print("4/6 수산·축산 추가 자료 읽기 (사료원료는 사용 안 함)")
    ext = load_extras()
    pairs = make_pairs(ret)
    pser = {sid: g[g["price"] > 0].set_index("date")["price"].sort_index() for sid, g in ret.groupby("sid")}   # 가격 0(미조사)은 짝 계산에서 제외
    wp_cache, ext_rows = {}, []

    print("5/6 시계열별 특징 만들기")
    out = []
    for sid, g in ret.groupby("sid"):
        g = g.sort_values("date")
        s = g.set_index("date")["price"]
        idx = pd.DatetimeIndex(s.index)
        item, series, cat, unit = g["item_name"].iat[0], g["series"].iat[0], g["category"].iat[0], g["unit"].mode().iat[0]
        f = pd.DataFrame(index=idx)
        f["sid"], f["item_name"], f["series"], f["category"], f["unit"] = sid, item, series, cat, unit
        f["kind_used"] = g.set_index("date")["kind_used"]
        f["price"] = s
        for lag in (1, 7, 14, 28, 91, 364):
            f[f"p_lag{lag}"] = asof(s, idx, lag)
        for lag in (7, 28):
            f[f"ret{lag}"] = f["price"] / f[f"p_lag{lag}"] - 1
        f["yoy"] = f["price"] / f["p_lag364"] - 1
        f["ma28_gap"] = f["price"] / s.rolling("28D").mean().reindex(idx) - 1
        f["vol28"] = s.pct_change().rolling("28D").std().reindex(idx)

        # 도매 (같은 품목·시계열, 없으면 품목 평균) → 소매 단위 환산
        wc = whs[whs["item_name"] == item]
        same = wc[wc["series"] == series]
        wc = same if len(same) else wc
        if len(wc):
            wu = wc["unit"].mode().iat[0]
            wc = wc[wc["unit"] == wu]
            ws = wc.groupby("date")["price"].mean()
            fac = factor(unit, wu)
            f["w_price_raw"] = asof(ws, idx, 0)
            for lag in (7, 28):
                f[f"w_ret{lag}"] = f["w_price_raw"] / asof(ws, idx, lag) - 1
            f["retail_w_ratio"] = f["price"] / (f["w_price_raw"] * fac) if fac else np.nan

        # 정산정보 물량
        m = mp[(mp["item_name"] == item) & (mp["series"] == series)].iloc[0]
        if pd.notna(m["mcls"]):
            x = it[it["mcls"] == m["mcls"]]
            if m["scls_keywords"]:
                kws = m["scls_keywords"].split("|")
                x = x[x["scls"].apply(lambda v: any((v.strip() == "") if kw == "(빈칸)" else (kw in v) for kw in kws))]
            dq = x.groupby("date")[["qty", "amount"]].sum().asfreq("D", fill_value=0)
            imp = x[x["scls"].str.contains("수입")].groupby("date")["qty"].sum().reindex(dq.index, fill_value=0)
            q7, q28 = dq["qty"].rolling(7).sum(), dq["qty"].rolling(28).sum()
            a7 = dq["amount"].rolling(7).sum()
            feat = pd.DataFrame({"q7": q7, "q28": q28, "q7_chg": q7 / q7.shift(7) - 1,
                                 "q28_yoy": q28 / q28.shift(364) - 1, "kprice7": a7 / q7,
                                 "import_share28": imp.rolling(28).sum() / q28})
            feat["kprice7_ret28"] = feat["kprice7"] / feat["kprice7"].shift(28) - 1
            feat = feat.replace([np.inf, -np.inf], np.nan)
            zero = (q7.reindex(idx).dropna() == 0).mean()
            if zero > 0.5:        # 가락시장 거래가 거의 없는 품목(녹두·호두 등)은 물량 특징을 쓰지 않음
                mp.loc[(mp["item_name"] == item) & (mp["series"] == series), "how"] += f" → 거래 적음(물량 0인 날 {zero:.0%}), 제외"
                m = m.copy(); m["mcls"] = np.nan
            else:
                f = f.join(feat.reindex(idx))
        if pd.notna(m["mcls"]):
            # 산지 비중 → 집중도, 산지 가중 날씨
            if m["mcls"] in share.index.get_level_values(0):
                sh = share.loc[m["mcls"]].unstack(level=0).asfreq("D", fill_value=0).fillna(0)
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
        # ── v0.2 추가 특징 ──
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
        for h in HORIZONS:
            f[f"y{h}"] = ahead(s, idx, h)
            f[f"y{h}_ret"] = f[f"y{h}"] / f["price"] - 1
        out.append(f.reset_index().rename(columns={"index": "date"}))

    mp.to_csv(DATA / "item_map_used.csv", index=False, encoding="utf-8-sig")
    em = pd.DataFrame(ext_rows)
    em.to_csv(DATA / "extra_map_used.csv", index=False, encoding="utf-8-sig")
    t = pd.concat(out, ignore_index=True)
    print("6/6 저장")
    num = t.select_dtypes("float").columns
    t[num] = t[num].replace([np.inf, -np.inf], np.nan).round(5)   # 0으로 나눈 값(무한대)은 빈칸으로
    t.to_csv(DATA / "train_daily.csv.gz", index=False, encoding="utf-8-sig", compression="gzip")
    sl = (t.groupby(["sid", "category", "item_name", "series", "unit"])
            .agg(first=("date", "min"), last=("date", "max"), rows=("date", "size"),
                 has_katsale=("q7", lambda v: v.notna().any()) if "q7" in t else ("date", "size"))
            .reset_index())
    sl = sl.merge(em[["sid", "extra"]], on="sid", how="left")
    sl.to_csv(DATA / "series_list.csv", index=False, encoding="utf-8-sig")
    print(f"    train_daily.csv.gz: {len(t):,}행 × {t.shape[1]}열, 시계열 {t['sid'].nunique()}개")
    print(f"    정산정보 물량이 붙은 시계열 {int(sl['has_katsale'].sum()) if 'q7' in t else 0}개")
    for label, pre in (("위판", "wp_q7_chg"), ("수온", "sst_south_a28"), ("도축", "sl_28_chg"), ("전염병", "dz_ai_28"), ("국산/수입 짝", "pair_ratio")):
        n = t.loc[t[pre].notna(), "sid"].nunique() if pre in t else 0
        print(f"    {label} 특징이 붙은 시계열 {n}개")
    print("    → data/extra_map_used.csv 에서 품목별로 무엇이 붙었는지 확인")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="학습 표 만들기 v0.2")
    ap.add_argument("--wipan-lag", type=int, default=0, help="위판 자료를 며칠 늦게 안다고 가정할지 (기본 0)")
    a = ap.parse_args()
    build(wipan_lag=a.wipan_lag)
