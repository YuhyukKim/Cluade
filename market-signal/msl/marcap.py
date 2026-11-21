"""FinanceData/marcap(KRX 일별 시세·시가총액) 연결.

marcap은 수정주가가 아니다. 대신 KRX의 '대비(Changes)'가 권리락·분할을 반영한 기준가 대비 값이므로
    기준가 = 종가 - 대비,   조정계수(그날) = 기준가 / 전 거래일 종가
로 분할·무상증자·감자·권리락 이벤트를 종목별로 복원해 수정주가를 만든다(현금배당은 반영하지 않음).
거래대금(Amount)·시가총액(Marcap)·상장주식수(Stocks)는 그날의 원자료를 그대로 쓴다.

산출물
  data/kr_mc/{code}.parquet : Open High Low Close Volume(수정) Amount Marcap Stocks RawClose
  data/kr_mc_universe.csv   : code, name, first, last, rows, delisted
"""
import glob
import os
import numpy as np
import pandas as pd

DATA = os.environ.get("MSL_DATA", "data")
COLS = ["Code", "Name", "Date", "Open", "High", "Low", "Close", "Volume", "Amount", "Marcap", "Stocks",
        "Market", "Changes"]
MARKETS = ("KOSPI", "KOSDAQ", "KOSDAQ GLOBAL")
EVENT_TOL = 0.002          # 기준가와 전일 종가가 0.2% 넘게 다르면 권리 이벤트로 본다


def read_raw(years=None):
    fs = sorted(glob.glob(f"{DATA}/marcap/marcap-*.parquet"))
    if years:
        fs = [f for f in fs if int(f[-12:-8]) in years]
    df = pd.concat([pd.read_parquet(f, columns=COLS) for f in fs], ignore_index=True)
    df = df[df["Market"].isin(MARKETS)]
    df = df[df["Code"].str.endswith("0")]                       # 보통주
    df = df[~df["Name"].str.contains("스팩|기업인수목적", na=False)]
    return df.sort_values(["Code", "Date"]).drop_duplicates(["Code", "Date"]).reset_index(drop=True)


def adjust(df):
    """종목별 누적 조정계수를 구해 수정 OHLCV를 붙인다. df는 Code, Date 정렬 상태."""
    code = df["Code"].values
    close = df["Close"].values.astype(float)
    base = close - df["Changes"].fillna(0).values.astype(float)
    prev = np.roll(close, 1)
    same = np.roll(code, 1) == code
    same[0] = False
    with np.errstate(invalid="ignore", divide="ignore"):
        step = np.where(same & (prev > 0) & (base > 0), base / prev, 1.0)
    step[~np.isfinite(step)] = 1.0
    step[np.abs(step - 1) <= EVENT_TOL] = 1.0                   # 호가단위·반올림 차이는 이벤트가 아니다
    df = df.assign(step=step)
    # 날짜 t의 계수 = t 이후에 발생한 모든 이벤트 step의 곱 (가장 최근 날짜의 계수는 1)
    rev = df.iloc[::-1]
    after = rev.groupby("Code", sort=False)["step"].cumprod().iloc[::-1]
    fac = (after / df["step"]).values
    out = df[["Code", "Name", "Date", "Amount", "Marcap", "Stocks"]].copy()
    for c in ("Open", "High", "Low", "Close"):
        out[c] = df[c].values * fac
    out["Volume"] = df["Volume"].values / fac
    out["RawClose"] = close
    out["step"] = step
    return out


def build(out_dir=None):
    out_dir = out_dir or f"{DATA}/kr_mc"
    os.makedirs(out_dir, exist_ok=True)
    adj = adjust(read_raw())
    cutoff = (adj["Date"].max() - pd.Timedelta(10, "D")).to_datetime64()
    rows = []
    keep = ["Open", "High", "Low", "Close", "Volume", "Amount", "Marcap", "Stocks", "RawClose"]
    for code, g in adj.groupby("Code", sort=False):
        g = g.set_index("Date")
        g[keep].to_parquet(f"{out_dir}/{code}.parquet")
        rows.append(dict(code=code, name=g["Name"].iloc[-1], first=g.index[0].date(), last=g.index[-1].date(),
                         rows=len(g), events=int((g["step"] != 1).sum()),
                         delisted=bool(g.index.values[-1] < cutoff)))
    pd.Series(np.sort(adj["Date"].unique()), name="Date").to_csv(f"{DATA}/kr_mc_calendar.csv", index=False)
    uni = pd.DataFrame(rows)
    uni.to_csv(f"{DATA}/kr_mc_universe.csv", index=False)
    ev = adj.loc[adj["step"] != 1, ["Code", "Name", "Date", "step"]]
    ev.to_csv(f"{DATA}/kr_mc_events.csv", index=False)
    return uni, ev


def wide(field, years=None, adj=None):
    """날짜 x 종목 행렬(팩터 검증·스캐너용)."""
    adj = adjust(read_raw(years)) if adj is None else adj
    return adj.pivot(index="Date", columns="Code", values=field)


if __name__ == "__main__":
    u, e = build()
    print(f"종목 {len(u):,}개 (상장폐지·거래종료 {int(u.delisted.sum()):,}개), 권리 이벤트 {len(e):,}건, "
          f"기간 {u['first'].min()} ~ {u['last'].max()}")
