"""한 구(LAWD_CD)의 아파트 매매 실거래를 기간 지정으로 받는다 → data/trades/<구코드>/<YYYYMM>.csv
fetch_trades.py와 같은 API·저장 형식. 이미 있는 달은 건너뛴다. (집예산 10년 이력 보강용)
사용: DATA_GO_KR_KEY=... python scripts/fetch_range.py 11110 201601 202511
"""
import csv, os, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_trades import call, parse, months, ROOT, ROWS

def main():
    lawd, a, b = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    raw = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not raw: sys.exit("DATA_GO_KR_KEY가 없습니다")
    key = raw if "%" in raw else urllib.parse.quote(raw, safe="")
    out = os.path.join(ROOT, "data", "trades", lawd); os.makedirs(out, exist_ok=True)
    calls = 0
    for ym in months(a, b):
        path = os.path.join(out, f"{ym}.csv")
        if os.path.exists(path): continue
        rows, page = [], 1
        while True:
            total, got = parse(call(key, lawd, ym, page, "trade")); calls += 1
            rows += got
            if page * ROWS >= total: break
            page += 1
        cols = sorted({k for r in rows for k in r}) or ["aptNm"]
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)
        print(f"{lawd} {ym}: {len(rows)}건")
        time.sleep(0.1)
    print(f"done {lawd} · API 호출 {calls}회")

if __name__ == "__main__":
    main()
