"""한국 종목의 액면분할·무상증자 이벤트를 Yahoo Finance에서 받아 data/kr_splits.csv로 저장한다.
네이버 수정주가는 가격만 조정되고 거래량은 조정되지 않으므로, 이 이벤트로 거래량을 소급 조정한다."""
import os, sys, time, warnings
import pandas as pd
import yfinance as yf
warnings.filterwarnings("ignore")
lst = pd.read_csv("data/kr_listing.csv", dtype={"Code": str})
sfx = {"KOSPI": ".KS", "KOSDAQ": ".KQ", "KOSDAQ GLOBAL": ".KQ"}
tick = [c + sfx[m] for c, m in zip(lst.Code, lst.Market)]
out = "data/kr_splits.csv"
done = set()
rows = []
if os.path.exists(out):
    prev = pd.read_csv(out, dtype={"code": str})
    rows = prev.values.tolist()
if os.path.exists("data/kr_splits_done.txt"):
    done = set(open("data/kr_splits_done.txt").read().split())
todo = [t for t in tick if t not in done]
print("todo", len(todo), flush=True)
B = 150
for i in range(0, len(todo), B):
    b = todo[i:i + B]
    try:
        d = yf.download(b, start="2014-01-01", actions=True, auto_adjust=False, progress=False, threads=True, group_by="ticker")
        for t in b:
            try:
                s = d[t]["Stock Splits"].dropna()
                s = s[s != 0]
                for dt, r in s.items():
                    rows.append([t[:6], str(dt.date()), float(r)])
            except Exception:
                pass
        done.update(b)
        pd.DataFrame(rows, columns=["code", "date", "ratio"]).to_csv(out, index=False)
        open("data/kr_splits_done.txt", "w").write(" ".join(sorted(done)))
        print(i + len(b), "events", len(rows), flush=True)
    except Exception as e:
        print("batch fail", i, str(e)[:100], flush=True)
        time.sleep(20)
print("finished", len(done), "tickers", len(rows), "events")
