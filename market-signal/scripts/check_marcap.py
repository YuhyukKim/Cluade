"""marcap에서 복원한 수정주가(data/kr_mc)를 네이버 수정주가(data/kr, scripts/fetch_kr.py)와 대조한다.
  1) 거래일 누락: 네이버에는 있는데 marcap에는 없는 종목-일
  2) 일간 수익률 불일치: 두 자료의 일간 수익률 차이가 0.5%p를 넘는 종목-일
  3) 권리 이벤트일(분할·증자·감자 등)에 복원한 수익률이 네이버와 1%p 안에서 맞는 비율
실행: python scripts/check_marcap.py  -> reports/marcap_check.json
"""
import glob, json, os
import numpy as np
import pandas as pd

DATA = os.environ.get("MSL_DATA", "data")
ev = pd.read_csv(f"{DATA}/kr_mc_events.csv", dtype={"Code": str}, parse_dates=["Date"])
evd = {c: set(g["Date"]) for c, g in ev.groupby("Code")}
tot = dict(stocks=0, naver_days=0, missing_in_marcap=0, common_ret_days=0, ret_mismatch=0, events=0, events_agree=0)
worst, per = [], []
for p in sorted(glob.glob(f"{DATA}/kr/*.csv")):
    code = os.path.basename(p)[:-4]
    q = f"{DATA}/kr_mc/{code}.parquet"
    if not os.path.exists(q):
        continue
    m = pd.read_parquet(q, columns=["Close", "Volume"])
    m = m[m["Volume"] > 0]["Close"]
    n = pd.read_csv(p, index_col=0, parse_dates=True)
    n = n[(n["Volume"] > 0) & (n.index >= m.index[0]) & (n.index <= m.index[-1])]["Close"]
    if len(n) < 30:
        continue
    miss = len(n.index.difference(m.index))
    idx = n.index.intersection(m.index)
    rn, rm = n.loc[idx].pct_change().iloc[1:], m.loc[idx].pct_change().iloc[1:]
    bad = int(((rn - rm).abs() > 0.005).sum())
    e = [d for d in evd.get(code, ()) if d in rn.index]
    tot["stocks"] += 1; tot["naver_days"] += len(n); tot["missing_in_marcap"] += miss
    tot["common_ret_days"] += len(rn); tot["ret_mismatch"] += bad
    tot["events"] += len(e); tot["events_agree"] += int(((rn.loc[e] - rm.loc[e]).abs() <= 0.01).sum()) if e else 0
    per.append((bad, len(rn), float(n.iloc[-1])))
    if miss > 20 or bad > 20:
        worst.append(dict(code=code, missing=miss, ret_mismatch=bad, days=len(n)))
tot["missing_share"] = tot["missing_in_marcap"] / tot["naver_days"]
tot["ret_mismatch_share"] = tot["ret_mismatch"] / tot["common_ret_days"]
tot["events_agree_share"] = tot["events_agree"] / max(tot["events"], 1)
per = pd.DataFrame(per, columns=["bad", "days", "last"])
tot["stocks_with_over_1pct_mismatch_days"] = int((per.bad / per.days > 0.01).sum())
tot["mismatch_from_those_stocks"] = int(per.bad[per.bad / per.days > 0.01].sum())
tot["median_last_price_of_those"] = float(per["last"][per.bad / per.days > 0.01].median())
tot["median_last_price_of_others"] = float(per["last"][per.bad / per.days <= 0.01].median())
tot["stocks_over_20_issues"] = sorted(worst, key=lambda r: -(r["missing"] + r["ret_mismatch"]))[:10]
json.dump(tot, open("reports/marcap_check.json", "w"), ensure_ascii=False, indent=1)
print(json.dumps(tot, ensure_ascii=False, indent=1))
