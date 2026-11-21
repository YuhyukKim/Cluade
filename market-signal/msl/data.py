"""일봉 로딩과 유니버스 구성.

한국: FinanceDataReader(네이버) 수정주가. 가격만 수정되고 거래량은 수정되지 않으므로
      Yahoo Finance의 분할·무상증자 이벤트(data/kr_splits.csv)로 거래량을 소급 조정한다.
미국: Yahoo Finance(분할 조정 가격·거래량).
"""
import os
import numpy as np
import pandas as pd

DATA = os.environ.get("MSL_DATA", "data")


def _read(path):
    d = pd.read_csv(path, index_col=0, parse_dates=True)
    d = d[["Open", "High", "Low", "Close", "Volume"]].astype(float)
    d = d[(d["Volume"] > 0) & (d["Open"] > 0) & (d["Close"] > 0)]
    return d[~d.index.duplicated()].sort_index()


def kr_universe():
    """(code, name, shares, delisted, path) 목록. 우선주·스팩 제외."""
    lst = pd.read_csv(f"{DATA}/kr_listing.csv", dtype={"Code": str})
    lst = lst[lst["Code"].str.endswith("0") & ~lst["Name"].str.contains("스팩")]
    rows = [(r.Code, r.Name, float(r.Stocks), False, f"{DATA}/kr/{r.Code}.csv") for r in lst.itertuples()]
    dp = f"{DATA}/kr_delisted.csv"
    if os.path.exists(dp):
        dl = pd.read_csv(dp, dtype={"Symbol": str})
        dl = dl[dl["Symbol"].str.endswith("0") & ~dl["Name"].str.contains("스팩")]
        rows += [(r.Symbol, r.Name, float(r.ListingShares), True, f"{DATA}/kr_delisted/{r.Symbol}.csv")
                 for r in dl.itertuples()]
    return [r for r in rows if os.path.exists(r[4])]


_SPLITS = None


def kr_splits():
    global _SPLITS
    if _SPLITS is None:
        p = f"{DATA}/kr_splits.csv"
        if os.path.exists(p):
            s = pd.read_csv(p, dtype={"code": str}, parse_dates=["date"])
            _SPLITS = {k: g[["date", "ratio"]].values.tolist() for k, g in s.groupby("code")}
        else:
            _SPLITS = {}
    return _SPLITS


def load_kr(code, path):
    """네이버 수정주가 + 거래량 보정.
    Yahoo의 한국 종목 분할 이벤트는 비율·날짜가 부정확한 경우가 많아(검증: data/kr_split_check.csv),
    (1) 비율이 4배 이상이고 실제 거래량 변화가 그 비율과 3배 이내로 맞을 때만 소급 조정하고,
    (2) 비율 1.3배 이상인 모든 이벤트 뒤 20거래일은 거래량 비율을 쓰지 않도록 vol_ok=False로 표시한다.
    KRX 원자료(거래대금·상장주식수)를 쓰게 되면 이 보정은 필요 없다."""
    d = _read(path)
    d["vol_ok"] = True
    for dt, ratio in kr_splits().get(code, []):
        if not ratio > 0:
            continue
        big = max(ratio, 1 / ratio)
        b = d.index < dt
        if big >= 4 and b.sum() >= 30 and (~b).sum() >= 30:
            shift = d["Volume"][~b].iloc[:30].median() / d["Volume"][b].iloc[-30:].median()
            if 1 / 3 <= shift / ratio <= 3:
                d.loc[b, "Volume"] *= ratio             # 분할 전 거래량을 분할 후 주식 수 기준으로 환산
        if big >= 1.3:
            after = np.where(~b)[0][:20]
            d.iloc[after, d.columns.get_loc("vol_ok")] = False
    return d


def us_universe():
    lst = pd.read_csv(f"{DATA}/us_listing.csv")
    rows = []
    for r in lst.itertuples():
        p = f"{DATA}/us/{r.symbol}.csv"
        if os.path.exists(p):
            rows.append((r.symbol, r.name, float(r.shares), False, p))
    return rows


def load_us(code, path):
    return _read(path)


def calendar(market):
    c = pd.read_csv(f"{DATA}/{market.lower()}_calendar.csv", parse_dates=["Date"])["Date"]
    return pd.DatetimeIndex(c)
