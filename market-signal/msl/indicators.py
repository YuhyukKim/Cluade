"""기술적 지표. 입력은 Open/High/Low/Close/Volume 열을 가진 일봉 DataFrame(날짜 오름차순)."""
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view


def rsi(close, n=14):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn)


def atr(df, n=14):
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def overhead_ratio(df, window=240):
    """과거 window일 거래량 중 대표가격이 당일 종가보다 높았던 날의 비중 = 현재가 위 대기 매물 비중."""
    tp = ((df["High"] + df["Low"] + df["Close"]) / 3).values
    vol = df["Volume"].values.astype(float)
    close = df["Close"].values
    out = np.full(len(df), np.nan)
    if len(df) >= window:
        tw = sliding_window_view(tp, window)
        vw = sliding_window_view(vol, window)
        c = close[window - 1:, None]
        tot = vw.sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            out[window - 1:] = np.where(tot > 0, (vw * (tw > c)).sum(axis=1) / tot, np.nan)
    return pd.Series(out, df.index)


def poc(df, window=120, bins=20):
    """과거 window일 매물대에서 거래량이 가장 많은 가격 구간의 중심(POC)."""
    tp = ((df["High"] + df["Low"] + df["Close"]) / 3).values
    hi, lo, vol = df["High"].values, df["Low"].values, df["Volume"].values.astype(float)
    n = len(df)
    out = np.full(n, np.nan)
    if n < window:
        return pd.Series(out, df.index)
    pmin = pd.Series(lo).rolling(window).min().values
    pmax = pd.Series(hi).rolling(window).max().values
    for t in range(window - 1, n):
        a, b = pmin[t], pmax[t]
        if not b > a:
            continue
        s = t - window + 1
        idx = np.minimum(((tp[s:t + 1] - a) / (b - a) * bins).astype(int), bins - 1)
        hist = np.bincount(idx, weights=vol[s:t + 1], minlength=bins)
        out[t] = a + (hist.argmax() + 0.5) * (b - a) / bins
    return pd.Series(out, df.index)


def add_indicators(df, need_poc=True):
    c, v = df["Close"], df["Volume"].astype(float)
    o = df.copy()
    for n in (20, 60, 120, 200):
        o[f"sma{n}"] = c.rolling(n).mean()
    o["ema50"] = c.ewm(span=50, adjust=False, min_periods=50).mean()
    o["rsi"] = rsi(c, 14)
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    o["macd"], o["macd_sig"] = macd, macd.ewm(span=9, adjust=False).mean()
    o["hist"] = o["macd"] - o["macd_sig"]
    mid, sd = c.rolling(20).mean(), c.rolling(20).std(ddof=0)
    o["bb_lo"] = mid - 2 * sd
    ll, hh = df["Low"].rolling(14).min(), df["High"].rolling(14).max()
    o["stk"] = (100 * (c - ll) / (hh - ll)).rolling(3).mean()
    o["std"] = o["stk"].rolling(3).mean()
    o["atr"] = atr(df, 14)
    obv = (np.sign(c.diff()).fillna(0) * v).cumsum()
    o["obv"], o["obv_ma60"] = obv, obv.rolling(60).mean()
    o["vratio"] = v / v.rolling(20).mean().shift(1)
    if "vol_ok" in o:                                  # 분할 직후에는 거래량 비율을 신뢰할 수 없다
        o["vratio"] = o["vratio"].where(o["vol_ok"])
    o["tv"] = o["Amount"] if "Amount" in o else c * v   # 거래대금: 원자료가 있으면 그것, 없으면 종가 x 거래량
    o["tv20"] = o["tv"].rolling(20).mean()
    o["overhead240"] = overhead_ratio(df, 240)
    if need_poc:
        o["poc"] = poc(df, 120, 20)
    rng = (df["High"] - df["Low"]).replace(0, np.nan)
    o["cloc"] = (c - df["Low"]) / rng
    return o
