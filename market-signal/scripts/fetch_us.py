"""미국 종목 유니버스와 일봉 수집.
목록: GitHub rreichel3/US-Stock-Symbols (나스닥 스크리너 전체 종목, 시가총액 포함)
일봉: Yahoo Finance (분할 조정 가격·거래량, 배당 미반영)
주의: 현재 상장 종목만 받으므로 생존편향이 있다.
실행: python scripts/fetch_us.py [시가총액 하한, 기본 2e9] [시작일, 기본 2014-01-01]
"""
import io, os, sys, time, json, warnings, urllib.request
import pandas as pd
import yfinance as yf
warnings.filterwarnings("ignore")
MIN_MCAP = float(sys.argv[1]) if len(sys.argv) > 1 else 2e9
START = sys.argv[2] if len(sys.argv) > 2 else "2014-01-01"
os.makedirs("data/us", exist_ok=True)
fr = []
for ex in ("nasdaq", "nyse", "amex"):
    url = f"https://raw.githubusercontent.com/rreichel3/US-Stock-Symbols/main/{ex}/{ex}_full_tickers.json"
    d = pd.DataFrame(json.load(urllib.request.urlopen(url, timeout=60)))
    d["exchange"] = ex
    fr.append(d)
d = pd.concat(fr)
d["mcap"] = pd.to_numeric(d["marketCap"], errors="coerce")
d["last"] = pd.to_numeric(d["lastsale"].astype(str).str.replace("$", "").str.replace(",", ""), errors="coerce")
u = d[(d.mcap >= MIN_MCAP) & d["last"].gt(0) & ~d.symbol.str.contains(r"[\^/]")]
u = u[~u.name.str.contains(r"Preferred|Depositary Shares|Warrant|Unit|Notes|Debenture|%", case=False, regex=True)]
u = u.sort_values("mcap", ascending=False).drop_duplicates("symbol")
u["shares"] = u.mcap / u["last"]
u[["symbol", "name", "exchange", "sector", "mcap", "last", "shares", "country"]].to_csv("data/us_listing.csv", index=False)
todo = [s for s in u.symbol if not os.path.exists(f"data/us/{s}.csv")]
print("유니버스", len(u), "받을 종목", len(todo), flush=True)
B = 100
for i in range(0, len(todo), B):
    b = todo[i:i + B]
    try:
        x = yf.download(b, start=START, auto_adjust=False, progress=False, threads=True, group_by="ticker")
        for s in b:
            try:
                y = x[s][["Open", "High", "Low", "Close", "Volume"]].dropna()
                if len(y):
                    y.index.name = "Date"
                    y.to_csv(f"data/us/{s}.csv")
            except Exception:
                pass
        print(i + len(b), len(os.listdir("data/us")), flush=True)
    except Exception as e:
        print("실패", i, str(e)[:100], flush=True)
        time.sleep(20)
spy = yf.Ticker("SPY").history(start=START, auto_adjust=False)
pd.DataFrame({"Date": spy.index.tz_localize(None)}).to_csv("data/us_calendar.csv", index=False)
print("완료", len(os.listdir("data/us")))
