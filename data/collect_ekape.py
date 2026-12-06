"""
축산물 경락가격 수집기 (v0.1) - 축산물품질평가원_축산물등급판정정보 (공공데이터포털 15058822)

받는 것
  pig   돈육대표가격 현황 (/auct/pigRepresentativePrice)  : 날짜별 돼지 지육 대표가격 (대표가격·박피·탕박)
  cattle 소도체 등급별 경락가격 (/auct/cattle)             : 날짜별 · 등급별 소 지육 경락가격 (전국 합계 + 도매시장별)

준비
  1) 공공데이터포털에서 '축산물품질평가원_축산물등급판정정보' 활용신청 (자동승인, 반영까지 1~2시간 걸릴 수 있음)
  2) .env 의 DATA_GO_KR_KEY (정산정보·위판과 같은 키, Decoding 키)

  python collect_ekape.py probe                                  # 최근 날짜로 한 번씩 불러서 열 이름과 값 확인 (호출 몇 번)
  python collect_ekape.py collect pig    --start 2016-01-01      # 돼지: 한 달씩 묶어서 요청 (약 130회)
  python collect_ekape.py collect cattle --start 2016-01-01      # 소: 하루씩 요청 (약 3,900회)
     --breed 024001          품종 코드 (024001 한우 / 024002 육우 / 024003 젖소 로 알려져 있음, probe 로 확인)
     --member 1 --of 3       여러 명이 나눠 받기 (각자 자기 키)
     --max-calls 900         이번 실행 최대 호출 수 (개발계정 하루 한도가 1,000회일 수 있음)
  중간에 끊기거나 한도에 걸리면 멈추고, 같은 명령을 다시 실행하면 이어서 받음.

결과 (data/)
  ekape_pig.csv            date, sableGubn(구분), costAmt(대표가격) … 응답의 모든 열
  ekape_cattle*.csv        date, gradeNm(등급), judgeBreedNm, judgeSexNm, CTotAmt(전체 가격), CTotCnt(두수) … 모든 열
  ekape_done_*.txt         받은 구간 기록 (지우지 마세요)
※ 응답 열을 그대로 다 저장하고, 정리는 preprocess.py 에서 함 (API 문서에 단위가 안 적혀 있어 probe 로 먼저 확인)
"""
import argparse
import csv
import os
import sys
import time
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
load_dotenv(HERE / ".env")
KEY = os.getenv("DATA_GO_KR_KEY", "")
BASE = "http://data.ekape.or.kr/openapi-data/service/user/grade"
DATA = HERE / "data"
CALLS = 0
EP = {"pig": "/auct/pigRepresentativePrice", "cattle": "/auct/cattle"}


def fetch(path, params):
    """XML 응답 → (item 목록[dict], totalCount, resultCode, resultMsg)."""
    global CALLS
    q = {"serviceKey": KEY, **params}
    last = None
    for attempt in range(4):
        r = None
        try:
            r = requests.get(BASE + path, params=q, timeout=90)
            CALLS += 1
            text = r.text.strip()
            if not text.startswith("<"):
                raise ValueError(f"XML이 아닌 응답: {text[:200]}")
            root = ET.fromstring(text)
            code = (root.findtext(".//resultCode") or root.findtext(".//returnReasonCode") or "").strip()
            msg = (root.findtext(".//resultMsg") or root.findtext(".//returnAuthMsg") or root.findtext(".//errMsg") or "").strip()
            items = [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]
            total = int((root.findtext(".//totalCount") or "0").strip() or 0)
            return items, total, code, msg
        except (requests.RequestException, ValueError, ET.ParseError) as e:
            last = f"{e} {r.text[:200] if r is not None else ''}"
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(last)


def ymd(d):
    return d.strftime("%Y%m%d")


def cmd_probe(a):
    day = date.today() - timedelta(days=1)
    while day.weekday() >= 5:                  # 주말이면 금요일로
        day -= timedelta(days=1)
    print(f"[1] 돼지 대표가격  {EP['pig']}  ({day - timedelta(days=9)} ~ {day})")
    try:
        items, total, code, msg = fetch(EP["pig"], {"startYmd": ymd(day - timedelta(days=9)), "endYmd": ymd(day),
                                                    "pageNo": 1, "numOfRows": 100})
        print(f"    결과코드 {code} {msg} · {total}건 (이번 응답 {len(items)}행)")
        for it in items[:6]:
            print("    ", it)
    except Exception as e:
        print("    실패:", e)

    print(f"\n[2] 소 등급별 경락가격  {EP['cattle']}  ({day}, 품종 {a.breed or '지정 안 함'})")
    params = {"startYmd": ymd(day), "endYmd": ymd(day)}
    if a.breed:
        params["breedCd"] = a.breed
    try:
        items, total, code, msg = fetch(EP["cattle"], params)
        print(f"    결과코드 {code} {msg} · 응답 {len(items)}행")
        for it in items[:4]:
            short = {k: v for k, v in it.items() if not (k.startswith("c_") or k.startswith("C_")) or k.lower().startswith("ctot")}
            print("    ", short)
        if items:
            print("    열 이름 전체:", ", ".join(items[0].keys()))
    except Exception as e:
        print("    실패:", e)

    print("\n[3] 가장 오래된 날짜 확인 (2016-01 첫 주)")
    for name in ("pig", "cattle"):
        try:
            p = {"startYmd": "20160104", "endYmd": "20160108"} if name == "pig" else {"startYmd": "20160105", "endYmd": "20160105"}
            if name == "pig":
                p.update(pageNo=1, numOfRows=50)
            items, total, code, msg = fetch(EP[name], p)
            print(f"    {name}: {len(items)}행 ({code} {msg})")
        except Exception as e:
            print(f"    {name}: 실패 {e}")
    print(f"\nprobe 호출 {CALLS}회. 위 결과를 그대로 보내 주세요.")


def split(units, member, of):
    size, extra = divmod(len(units), of)
    lo = (member - 1) * size + min(member - 1, extra)
    return units[lo:lo + size + (1 if member <= extra else 0)]


def cmd_collect(a):
    start, end = date.fromisoformat(a.start), date.fromisoformat(a.end)
    tag = a.what + (f"_{a.breed}" if a.what == "cattle" and a.breed else "") + (f"_m{a.member}" if a.member else "")
    out, done_f = DATA / f"ekape_{tag}.csv", DATA / f"ekape_done_{tag}.txt"
    DATA.mkdir(exist_ok=True)

    if a.what == "pig":                        # 한 달씩
        units, d = [], start.replace(day=1)
        while d <= end:
            nxt = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
            units.append((max(d, start), min(nxt - timedelta(days=1), end)))
            d = nxt
    else:                                      # 하루씩 (주말 제외 — 경매 없음)
        units = [(start + timedelta(days=i),) * 2 for i in range((end - start).days + 1)
                 if (start + timedelta(days=i)).weekday() < 5]
    if a.member:
        units = split(units, a.member, a.of)
    done = set(done_f.read_text(encoding="utf-8").split("\n")) if done_f.exists() else set()
    units = [u for u in units if f"{u[0]}|{u[1]}" not in done]
    print(f"[{tag}] 남은 구간 {len(units)}개 · 이번 실행 최대 {a.max_calls}회 → {out.name}")

    fields = None
    if out.exists():
        with open(out, encoding="utf-8-sig") as fr:
            fields = next(csv.reader(fr), None)
    fails, rows_saved = 0, 0
    with open(out, "a", newline="", encoding="utf-8-sig") as fw, open(done_f, "a", encoding="utf-8") as dlog:
        writer = csv.DictWriter(fw, fieldnames=fields, extrasaction="ignore") if fields else None
        for k, (s, e) in enumerate(units, 1):
            if CALLS >= a.max_calls:
                print(f"\n최대 호출 수({a.max_calls}) 도달. 같은 명령을 다시 실행하면 이어서 받습니다.")
                break
            try:
                if a.what == "pig":
                    items, page = [], 1
                    while True:
                        got, total, code, msg = fetch(EP["pig"], {"startYmd": ymd(s), "endYmd": ymd(e), "pageNo": page, "numOfRows": 1000})
                        if code not in ("", "00", "0"):
                            raise RuntimeError(f"결과코드 {code} {msg}")
                        items += got
                        if len(items) >= total or not got:
                            break
                        page += 1
                    for it in items:
                        it["date"] = it.get("sumYmd", "")
                else:
                    p = {"startYmd": ymd(s), "endYmd": ymd(e)}
                    if a.breed:
                        p["breedCd"] = a.breed
                    items, total, code, msg = fetch(EP["cattle"], p)
                    if code not in ("", "00", "0"):
                        raise RuntimeError(f"결과코드 {code} {msg}")
                    for it in items:
                        it["date"] = s.isoformat()
            except Exception as ex:
                fails += 1
                print(f"  실패 {s}~{e}: {ex}")
                if fails >= 5:
                    print("\n연속 5번 실패해서 멈췄습니다. 하루 한도이거나 활용신청 반영 전일 수 있어요. 나중에 다시 실행하면 이어집니다.")
                    break
                continue
            fails = 0
            if items:
                if writer is None:
                    fields = ["date"] + [c for c in items[0].keys() if c != "date"]
                    for it in items[1:]:
                        fields += [c for c in it if c not in fields]
                    writer = csv.DictWriter(fw, fieldnames=fields, extrasaction="ignore")
                    writer.writeheader()
                for it in items:
                    writer.writerow(it)
                rows_saved += len(items)
                fw.flush()
            dlog.write(f"{s}|{e}\n"); dlog.flush()
            if k % 20 == 0 or k == len(units):
                print(f"  [{k}/{len(units)}] {s} ~ {e} · 이번 {len(items)}행 · 누적 호출 {CALLS}회")
    print(f"\n끝. 호출 {CALLS}회 · 저장 {rows_saved:,}행 → {out}")


def cmd_merge(a):
    import glob
    import pandas as pd
    for what in ("pig", "cattle"):
        files = [f for f in sorted(glob.glob(str(DATA / f"ekape_{what}*.csv"))) if not f.endswith("_all.csv")]
        if not files:
            continue
        df = pd.concat([pd.read_csv(f, dtype=str) for f in files]).drop_duplicates()
        df.to_csv(DATA / f"ekape_{what}_all.csv", index=False, encoding="utf-8-sig")
        print(f"{what}: 파일 {len(files)}개 → {len(df):,}행 · {df['date'].min()} ~ {df['date'].max()} → ekape_{what}_all.csv")


def main():
    ap = argparse.ArgumentParser(description="축산물 경락가격 수집 (축산물품질평가원)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe")
    p.add_argument("--breed", default="", help="소 품종 코드 (예: 024001)")
    c = sub.add_parser("collect")
    c.add_argument("what", choices=["pig", "cattle"])
    c.add_argument("--start", default="2016-01-01")
    c.add_argument("--end", default=(date.today() - timedelta(days=1)).isoformat())
    c.add_argument("--breed", default="", help="소 품종 코드 (생략하면 전체)")
    c.add_argument("--max-calls", type=int, default=900)
    c.add_argument("--member", type=int)
    c.add_argument("--of", type=int, default=3)
    sub.add_parser("merge", help="나눠 받은 파일 합치기")
    a = ap.parse_args()
    if a.cmd == "merge":
        return cmd_merge(a)
    if not KEY:
        sys.exit(".env 에 DATA_GO_KR_KEY 를 넣어 주세요.")
    {"probe": cmd_probe, "collect": cmd_collect}[a.cmd](a)


if __name__ == "__main__":
    main()
