"""국면 판정용 시장가격 내려받기 (Yahoo Finance, 배당·분배금 반영 수정종가).
지수: KOSPI, KOSDAQ, S&P 500, VIX / 금리: 미 3개월·10년 / 환율: 달러지수, 달러-원
성장 대용치: 구리·금 선물, 경기소비재(XLY)·필수소비재(XLP), 하이일드(HYG)·국채(IEF)
물가 대용치: 물가채(TIP), 원자재(DBC), 유가(CL=F)
실행: python scripts/fetch_macro.py   -> data/macro_px.parquet
"""
import os
import warnings
import pandas as pd
import yfinance as yf

warnings.filterwarnings("ignore")
DATA = os.environ.get("MSL_DATA", "data")
TICKERS = ["^KS11", "^KQ11", "^GSPC", "^VIX", "^IRX", "^TNX", "DX-Y.NYB", "KRW=X", "SPY", "EWY",
           "HG=F", "GC=F", "CL=F", "XLY", "XLP", "HYG", "IEF", "TIP", "DBC", "TLT", "SHY", "BIL"]
os.makedirs(DATA, exist_ok=True)
x = yf.download(TICKERS, start="1999-01-01", auto_adjust=True, progress=False, threads=True)["Close"]
x.index = pd.DatetimeIndex(x.index).tz_localize(None)
x = x.dropna(how="all").sort_index()
miss = [t for t in TICKERS if t not in x.columns or x[t].notna().sum() < 500]
if miss:
    raise SystemExit(f"받지 못한 자료: {miss}")
x.to_parquet(f"{DATA}/macro_px.parquet")
print(x.shape, x.index[0].date(), x.index[-1].date())
