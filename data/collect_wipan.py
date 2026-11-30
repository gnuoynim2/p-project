"""
수협 위판 실적 수집기 (v0.2, 혼자 받기용) - 해양수산부_일자별위탁판매현황 (공공데이터포털 15102791)

이 데이터는 '파일 데이터'라서 매달 올라오는 파일(예: _20261031)마다 API 주소가 따로 있다.
수집기는 주소 목록을 받아, 파일마다 모든 페이지를 받고, 바로 '날짜 × 품종 × 상태'로 합쳐 저장한다.
(한 달 원본 약 70만 행 → 수천 행)

  1) python collect_wipan.py probe      # 몇 달치가 있는지, 한 페이지 최대 행 수 확인 (호출 수십 번)
  2) python collect_wipan.py collect    # 전부 받기. 하루 한도 전에 멈추면 다음 날 같은 명령으로 이어받기

.env 에 공공데이터포털 인증키(Decoding)를 DATA_GO_KR_KEY=... 로 (정산정보와 같은 키)

결과 (data/)
  wipan_daily.csv          date, code(표준코드), item(품종), state(활어·선어·냉동·건어…), kg, amount, n_rows  ← 최종
  wipan_market_daily.csv   date, market(위판장), code, item, state, kg, amount                        ← 지역별 분석용
  wipan_parts/             페이지별 중간 결과 (이어받기용, 지우지 마세요)
"""
import argparse
import csv
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

import requests
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
load_dotenv(HERE / ".env")
KEY = os.getenv("DATA_GO_KR_KEY", "")
OAS = "https://infuser.odcloud.kr/oas/docs?namespace=15102791/v1"
BASE = "https://api.odcloud.kr/api"
DATA = HERE / "data"
PARTS = DATA / "wipan_parts"
DONE = PARTS / "done.txt"
DAILY_F = ["date", "code", "item", "state", "kg", "amount", "n_rows"]
MARKET_F = ["date", "market", "code", "item", "state", "kg", "amount"]
CALLS = 0


def endpoints():
    """월별 파일마다 하나씩 있는 API 주소 목록 (최신 파일이 앞)."""
    r = requests.get(OAS, timeout=60)
    r.raise_for_status()
    out = [{"path": p, "name": (ops.get("get") or {}).get("summary") or p} for p, ops in r.json().get("paths", {}).items()]
    return sorted(out, key=lambda e: e["name"], reverse=True)


def fetch(path, page, per):
    global CALLS
    for attempt in range(4):
        r = None
        try:
            r = requests.get(BASE + path, params={"page": page, "perPage": per, "returnType": "JSON", "serviceKey": KEY}, timeout=120)
            CALLS += 1
            js = r.json()
            if "data" not in js:
                raise ValueError(json.dumps(js, ensure_ascii=False)[:200])
            return js["data"], int(js.get("totalCount") or js.get("matchCount") or 0)
        except (requests.RequestException, ValueError) as e:
            if attempt == 3:
                raise RuntimeError(f"{e} {r.text[:200] if r is not None else ''}")
            time.sleep(3 * (attempt + 1))


def clean(x):
    """앞뒤 공백과 따옴표 제거 (2024-12 파일처럼 '2024-12-01' 로 오는 경우 대비)."""
    return str(x if x is not None else "").strip().strip("'\"").strip()


def norm_date(x):
    """'2024-12-01', 20241201, 2024.12.01 → 2024-12-01"""
    digits = "".join(ch for ch in clean(x) if ch.isdigit())
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}" if len(digits) >= 8 else clean(x)


def num(x):
    try:
        return float(clean(x).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def best_page_size(path):
    """한 페이지에 실제로 오는 최대 행 수 (10000 → 5000 → 1000 순으로 시험)."""
    for n in (10000, 5000, 1000):
        try:
            rows, total = fetch(path, 1, n)
            if len(rows) >= min(n, total):
                return n
        except Exception:
            pass
    return 1000


def cmd_probe(a):
    eps = endpoints()
    print(f"[월별 파일 목록] {len(eps)}개")
    for e in eps:
        print(f"  {e['name']}")
    if not eps:
        print("목록이 비어 있어요. 활용 신청 승인 여부와 키를 확인해 주세요.")
        return
    print("\n[파일마다 행 수와 날짜]")
    total_rows = 0
    for e in eps:
        try:
            rows, total = fetch(e["path"], 1, 3)
            total_rows += total
            print(f"  {e['name']}: {total:,}행 · 날짜 예 {rows[0].get('위판일자') if rows else '-'}")
        except Exception as ex:
            print(f"  {e['name']}: 실패 {ex}")
    n = best_page_size(eps[0]["path"])
    calls = -(-total_rows // n) + len(eps)
    print(f"\n한 페이지 최대 {n:,}행 → 전부 받는 데 약 {calls:,}회 호출 (하루 약 9,800회까지 받고 멈춤 → 약 {-(-calls // 9800)}일)")
    print(f"probe 호출 {CALLS}회")


def build_final():
    """페이지별 중간 결과를 모아 같은 날짜·품종끼리 더해 최종 파일을 만든다."""
    import pandas as pd
    for prefix, out, keys in (("d_", "wipan_daily.csv", ["date", "code", "item", "state"]),
                              ("m_", "wipan_market_daily.csv", ["date", "market", "code", "item", "state"])):
        files = sorted(PARTS.glob(prefix + "*.csv"))
        if not files:
            continue
        df = pd.concat([pd.read_csv(f, dtype={"code": str}) for f in files])
        cols = [c for c in ("kg", "amount", "n_rows") if c in df]
        res = df.groupby(keys, as_index=False)[cols].sum().sort_values(keys)
        res.to_csv(DATA / out, index=False, encoding="utf-8-sig")
        print(f"  {out}: {len(res):,}행 · {res['date'].min()} ~ {res['date'].max()} ({res['date'].nunique()}일)")


def cmd_collect(a):
    eps = endpoints()
    if not eps:
        sys.exit("파일 목록이 비어 있어요. 활용 신청 승인 여부와 키를 확인해 주세요.")
    PARTS.mkdir(parents=True, exist_ok=True)
    done = set(DONE.read_text(encoding="utf-8").split("\n")) if DONE.exists() else set()
    rows_per = a.rows or best_page_size(eps[0]["path"])
    print(f"월별 파일 {len(eps)}개 · 한 페이지 {rows_per:,}행 · 이번 실행 최대 {a.max_calls:,}회")
    fails, stopped = 0, False
    with open(DONE, "a", encoding="utf-8") as dlog:
        for i, e in enumerate(eps, 1):
            if f"{e['path']}|ALL" in done:
                continue
            page, total = 1, None
            while total is None or (page - 1) * rows_per < total:
                key = f"{e['path']}|{rows_per}|{page}"
                if key in done:
                    page += 1
                    if total is None:
                        _, total = fetch(e["path"], 1, 1)
                    continue
                if CALLS >= a.max_calls:
                    print(f"\n이번 최대 호출 수({a.max_calls:,}) 도달. 내일 같은 명령을 다시 실행하면 이어서 받습니다.")
                    stopped = True
                    break
                try:
                    rows, total = fetch(e["path"], page, rows_per)
                except Exception as ex:
                    fails += 1
                    print(f"  실패 {e['name']} {page}쪽: {ex}")
                    if fails >= 5:
                        print("\n연속 5번 실패해서 멈췄습니다. 하루 한도일 수 있어요. 내일 다시 실행하면 이어집니다.")
                        stopped = True
                        break
                    continue
                fails = 0
                if not rows:
                    break
                agg, magg = defaultdict(lambda: [0.0, 0.0, 0]), defaultdict(lambda: [0.0, 0.0])
                for r in rows:
                    kg, amt = num(r.get("위판중량")), num(r.get("위판금액"))
                    d, code, item, state = norm_date(r.get("위판일자")), clean(r.get("수산물표준코드")), clean(r.get("수산물표준코드명")), clean(r.get("어종상태명"))
                    k = (d, code, item, state)
                    agg[k][0] += kg; agg[k][1] += amt; agg[k][2] += 1
                    mk = (d, clean(r.get("위판장명")), code, item, state)
                    magg[mk][0] += kg; magg[mk][1] += amt
                tag = f"{e['path'].split(':')[-1]}_{page:04d}"
                with open(PARTS / f"d_{tag}.csv", "w", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=DAILY_F); w.writeheader()
                    for (d, c, n, s), (kg, amt, cnt) in agg.items():
                        w.writerow({"date": d, "code": c, "item": n, "state": s, "kg": round(kg, 1), "amount": round(amt), "n_rows": cnt})
                with open(PARTS / f"m_{tag}.csv", "w", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=MARKET_F); w.writeheader()
                    for (d, m, c, n, s), (kg, amt) in magg.items():
                        w.writerow({"date": d, "market": m, "code": c, "item": n, "state": s, "kg": round(kg, 1), "amount": round(amt)})
                dlog.write(key + "\n"); dlog.flush()
                page += 1
            if stopped:
                break
            dlog.write(f"{e['path']}|ALL\n"); dlog.flush()
            print(f"  [{i}/{len(eps)}] {e['name']} 완료 ({total or 0:,}행) · 누적 호출 {CALLS:,}회")
    print("\n최종 파일 만드는 중…")
    build_final()
    print(f"호출 {CALLS:,}회" + (" · 아직 남은 파일이 있어요" if stopped else " · 전부 받았어요"))


def main():
    ap = argparse.ArgumentParser(description="수협 위판 실적 수집 (혼자 받기)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe")
    c = sub.add_parser("collect")
    c.add_argument("--rows", type=int, help="한 페이지 행 수 (생략하면 자동으로 최대값 확인)")
    c.add_argument("--max-calls", type=int, default=9800)
    a = ap.parse_args()
    if not KEY:
        sys.exit(".env 에 DATA_GO_KR_KEY 를 넣어 주세요.")
    {"probe": cmd_probe, "collect": cmd_collect}[a.cmd](a)


if __name__ == "__main__":
    main()
