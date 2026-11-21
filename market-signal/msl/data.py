"""일봉 로딩과 유니버스 구성.

한국: FinanceData/marcap(KRX 원자료)에서 복원한 수정주가·수정거래량 + 시점별 거래대금·시가총액.
미국: Yahoo Finance(분할 조정 가격·거래량). 시가총액은 '종가 x 현재 주식수' 근사.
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
    """(code, name, shares, delisted, path) 목록. marcap 기반(보통주, 스팩 제외, 상장폐지 종목 포함).
    시가총액은 시점별 원자료를 쓰므로 shares는 쓰지 않는다."""
    u = pd.read_csv(f"{DATA}/kr_mc_universe.csv", dtype={"code": str})
    return [(r.code, r.name, float("nan"), bool(r.delisted), f"{DATA}/kr_mc/{r.code}.parquet") for r in u.itertuples()]


def load_kr(code, path):
    """marcap 원자료에서 복원한 수정 OHLCV + 그날의 거래대금(Amount)·시가총액(Marcap). msl/marcap.py 참조.
    거래가 없던 날(거래정지 등)은 뺀다."""
    d = pd.read_parquet(path)
    d = d[(d["Volume"] > 0) & (d["Open"] > 0) & (d["Close"] > 0)]
    return d[["Open", "High", "Low", "Close", "Volume", "Amount", "Marcap"]].astype(float)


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
    p = f"{DATA}/kr_mc_calendar.csv" if market == "KR" else f"{DATA}/{market.lower()}_calendar.csv"
    c = pd.read_csv(p, parse_dates=["Date"])["Date"]
    return pd.DatetimeIndex(c)
