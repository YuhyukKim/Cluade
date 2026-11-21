"""코스피·코스닥 일봉 수집 (FinanceDataReader/네이버 수정주가). 상장폐지 보통주 포함.
이미 받은 종목은 건너뛴다. 갱신하려면 data/kr 폴더의 파일을 지우고 다시 실행한다.
실행: python scripts/fetch_kr.py
"""
import os, time, warnings
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
import FinanceDataReader as fdr
warnings.filterwarnings("ignore")
START = "2014-01-01"
os.makedirs("data/kr", exist_ok=True); os.makedirs("data/kr_delisted", exist_ok=True)

def fetch(code, out):
    if os.path.exists(out):
        return 0
    for k in range(3):
        try:
            d = fdr.DataReader(code, START)
            if len(d):
                d.to_csv(out)
            return len(d)
        except Exception:
            time.sleep(1 + k)
    return -1

lst = fdr.StockListing("KRX")
lst = lst[lst["Market"].isin(["KOSPI", "KOSDAQ", "KOSDAQ GLOBAL"])]
lst.to_csv("data/kr_listing.csv", index=False)
dl = fdr.StockListing("KRX-DELISTING")
dl["Symbol"] = dl["Symbol"].astype(str)
dl = dl[(dl.SecuGroup == "주권") & (dl.Kind == "보통주") & dl.Market.isin(["KOSPI", "KOSDAQ"])
        & (dl.DelistingDate >= "2015-01-01") & (dl.Symbol.str.len() == 6)]
dl.to_csv("data/kr_delisted.csv", index=False)
cal = fdr.DataReader("KS11", START)
pd.DataFrame({"Date": cal.index}).to_csv("data/kr_calendar.csv", index=False)
jobs = [(c, f"data/kr/{c}.csv") for c in lst["Code"]]
jobs += [(c, f"data/kr_delisted/{c}.csv") for c, n in zip(dl.Symbol, dl.Name) if "스팩" not in n]
with ThreadPoolExecutor(12) as ex:
    res = list(ex.map(lambda j: fetch(*j), jobs))
print("종목", len(jobs), "새로 받음", sum(r > 0 for r in res), "실패", sum(r < 0 for r in res))
