"""국토교통부 아파트 매매 실거래가 상세 자료 → data/trades/<구코드>/<YYYYMM>.csv
국토교통부 아파트 전월세 실거래가 자료 → data/rents/<구코드>/<YYYYMM>.csv (requests.csv의 kind 열이 rent인 줄)

환경변수 DATA_GO_KR_KEY: data.go.kr 일반 인증키(Encoding 또는 Decoding 아무거나).
서울 25개 구는 requests.csv와 상관없이 매매·전월세 최근 REFRESH_MONTHS개월을 매번 다시 받는다(신고 지연 반영).
requests.csv(구 코드, 시작월, 끝월, 메모, kind)는 과거 자료 요청용. 끝월을 비우면 이번 달까지. 이미 받은 과거 달은 건너뛴다.
구·월별 수집 시각과 건수는 data/_status.json에 남긴다.
"""
import csv, json, os, sys, time, datetime as dt, urllib.parse, urllib.request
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

# 정기 갱신 대상: 서울 25개 구. requests.csv의 끝월과 상관없이 매매·전월세 최근 REFRESH_MONTHS개월을 늘 다시 받는다.
SEOUL = ["11110", "11140", "11170", "11200", "11215", "11230", "11260", "11290", "11305", "11320", "11350", "11380", "11410",
         "11440", "11470", "11500", "11530", "11545", "11560", "11590", "11620", "11650", "11680", "11710", "11740"]
STATUS = os.path.join(ROOT, "data", "_status.json")

def back(now_ym, n):          # 이번 달을 포함해 n개월 전의 시작 월
    y, m = divmod(now_ym, 100); m -= n - 1
    while m < 1: y, m = y - 1, m + 12
    return y * 100 + m

def plan(reqs, now_ym):
    """받을 (kind, 구, 월) 목록. 정기 갱신분을 먼저, requests.csv의 과거 자료를 뒤에. 끝월이 비었거나 이번 달보다 뒤면 이번 달까지."""
    rf = back(now_ym, REFRESH_MONTHS); out, seen = [], set()
    def add(kind, lawd, ym, force):
        k = (kind, lawd, ym)
        if k in seen: return
        if not force and os.path.exists(os.path.join(ROOT, "data", OUT[kind], lawd, f"{ym}.csv")): return
        seen.add(k); out.append(k)
    for lawd in SEOUL:
        for kind in ("trade", "rent"):
            for ym in months(rf, now_ym): add(kind, lawd, ym, True)
    for rq in reqs:
        kind = (rq.get("kind") or "trade").strip() or "trade"          # 빈칸은 매매
        to = (rq.get("to_ym") or "").strip(); b = min(int(to), now_ym) if to else now_ym
        for ym in months(int(rq["from_ym"]), b): add(kind, rq["lawd_cd"].strip(), ym, int(ym) >= rf)
    return out

def n_rows(path):
    if not os.path.exists(path): return 0
    with open(path, encoding="utf-8-sig", newline="") as f: return max(0, sum(1 for _ in csv.reader(f)) - 1)

def main():
    raw = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not raw: sys.exit("DATA_GO_KR_KEY가 없습니다 (GitHub Secrets에 등록)")
    key = raw if "%" in raw else urllib.parse.quote(raw, safe="")
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))); now_ym = now.year * 100 + now.month      # 한국 시간 기준
    with open(os.path.join(ROOT, "requests.csv"), encoding="utf-8") as f:
        reqs = list(csv.DictReader(f))
    status = json.load(open(STATUS, encoding="utf-8")) if os.path.exists(STATUS) else {}
    calls, ok, fails = 0, 0, []
    for kind, lawd, ym in plan(reqs, now_ym):
        out = os.path.join(ROOT, "data", OUT[kind], lawd); os.makedirs(out, exist_ok=True); path = os.path.join(out, f"{ym}.csv")
        try:
            rows, page = [], 1
            while True:
                total, got = parse(call(key, lawd, ym, page, kind)); calls += 1
                rows += got
                if page * ROWS >= total or not got: break
                page += 1
            old = n_rows(path)
            if len(rows) < total: raise RuntimeError(f"일부만 받음 {len(rows)}/{total}")
            if old >= 20 and len(rows) < old * 0.5: raise RuntimeError(f"기존 {old}건보다 크게 적음({len(rows)}건) — 덮어쓰지 않음")
        except Exception as e:          # 한 구가 실패해도 나머지는 받는다. 주소에 키가 있으므로 예외 종류와 짧은 설명만 남긴다
            msg = str(e) if isinstance(e, RuntimeError) else type(e).__name__
            fails.append(f"{kind} {lawd} {ym}: {msg}"); print(f"::warning::{fails[-1]}"); continue
        cols = sorted({k for r in rows for k in r})
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)
        ok += 1; st = status.setdefault(f"{OUT[kind]}/{lawd}", {})
        if int(ym) >= back(now_ym, REFRESH_MONTHS): st.setdefault("recent", {})[ym] = {"at": now.strftime("%Y-%m-%d %H:%M"), "n": len(rows)}
        st["recent"] = {k: v for k, v in sorted(st.get("recent", {}).items())[-REFRESH_MONTHS:]}
        print(f"{kind} {lawd} {ym}: {len(rows)}건 (total {total})")
        time.sleep(0.15)
    with open(STATUS, "w", encoding="utf-8") as f: json.dump(status, f, ensure_ascii=False, indent=1, sort_keys=True)
    print(f"done · API 호출 {calls}회 · 성공 {ok} · 실패 {len(fails)}")
    if fails and not ok: sys.exit("모두 실패")

if __name__ == "__main__":
    main()
