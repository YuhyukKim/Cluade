"""국토교통부 아파트 매매 실거래가 상세 자료 → data/trades/<구코드>/<YYYYMM>.csv
국토교통부 아파트 전월세 실거래가 자료 → data/rents/<구코드>/<YYYYMM>.csv (requests.csv의 kind 열이 rent인 줄)

환경변수 DATA_GO_KR_KEY: data.go.kr 일반 인증키(Encoding 또는 Decoding 아무거나).
requests.csv의 각 줄(구 코드, 시작월, 끝월)을 월별로 받는다.
이미 받은 달은 건너뛰되, 최근 REFRESH_MONTHS개월은 신고 지연(계약 후 30일 이내 신고)을 반영하려고 매번 다시 받는다.
'끝월'이 이번 달보다 뒤면 이번 달까지만 받는다.
"""
import csv, os, sys, time, datetime as dt, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

BASE = {"trade": "https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev",
        "rent": "https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent"}
OUT = {"trade": "trades", "rent": "rents"}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REFRESH_MONTHS = int(os.environ.get("REFRESH_MONTHS", "3"))
ROWS = 1000

def months(a, b):
    y, m = divmod(a, 100)
    while y * 100 + m <= b:
        yield f"{y}{m:02d}"
        m += 1
        if m > 12: y, m = y + 1, 1

def call(key, lawd, ym, page, kind="trade"):
    q = urllib.parse.urlencode({"LAWD_CD": lawd, "DEAL_YMD": ym, "pageNo": page, "numOfRows": ROWS})
    url = f"{BASE[kind]}?serviceKey={key}&{q}"            # 키는 이미 인코딩된 형태로 붙인다
    for i in range(4):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return r.read()
        except Exception as e:  # 일시 오류는 재시도
            if i == 3: raise
            time.sleep(3 * (i + 1))

def parse(xml):
    t = ET.fromstring(xml)
    code = (t.findtext("header/resultCode") or "").strip()
    if code not in ("000", "00"):
        raise RuntimeError(f"API 오류 {code}: {t.findtext('header/resultMsg')}")
    total = int(t.findtext("body/totalCount") or 0)
    rows = [{c.tag: (c.text or "").strip() for c in it} for it in t.iter("item")]
    return total, rows

def main():
    raw = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not raw: sys.exit("DATA_GO_KR_KEY가 없습니다 (GitHub Secrets에 등록)")
    key = raw if "%" in raw else urllib.parse.quote(raw, safe="")
    today = dt.date.today(); now_ym = today.year * 100 + today.month
    y, m = divmod(now_ym, 100); m -= REFRESH_MONTHS - 1
    while m < 1: y, m = y - 1, m + 12
    refresh_from = y * 100 + m
    with open(os.path.join(ROOT, "requests.csv"), encoding="utf-8") as f:
        reqs = list(csv.DictReader(f))
    calls = 0
    for rq in reqs:
        lawd = rq["lawd_cd"].strip(); a = int(rq["from_ym"]); b = min(int(rq["to_ym"]), now_ym)
        kind = (rq.get("kind") or "trade").strip() or "trade"          # 빈칸은 매매
        out = os.path.join(ROOT, "data", OUT[kind], lawd); os.makedirs(out, exist_ok=True)
        for ym in months(a, b):
            path = os.path.join(out, f"{ym}.csv")
            if os.path.exists(path) and int(ym) < refresh_from: continue
            rows, page = [], 1
            while True:
                total, got = parse(call(key, lawd, ym, page, kind)); calls += 1
                rows += got
                if page * ROWS >= total: break
                page += 1
            cols = sorted({k for r in rows for k in r})
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)
            print(f"{kind} {lawd} {ym}: {len(rows)}건 (total {total})")
            time.sleep(0.15)
    print(f"done · API 호출 {calls}회")

if __name__ == "__main__":
    main()
