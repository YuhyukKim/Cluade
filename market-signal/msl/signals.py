"""매수·매도 신호 정의. 모든 신호는 t일 종가까지의 데이터만 쓴다(체결은 t+1일 시가 가정)."""
import pandas as pd
from .config import P


def _cross_up(a, b):
    return (a > b) & (a.shift(1) <= b.shift(1))


def all_signals(d, p=P, mkt=None, mcap=None):
    """신호 이름 -> 불리언 시리즈. mkt는 config.KR/US, mcap은 시점별 시가총액 시리즈(없으면 교재 규칙 생략)."""
    c = d["Close"]
    tma = d[f"sma{p['trend_ma']}"]
    up = c > tma
    trend = up & (d["sma60"] > tma)
    hist_turn = (d["hist"] > d["hist"].shift(1)) & (d["hist"].shift(1) <= d["hist"].shift(2))
    bullish = (c > d["Open"]) & (d["cloc"] >= 0.5)
    vol_ok = d["vratio"] >= p["vr"]
    s = {}

    # --- 매수: 돌파
    hi60 = c.shift(1).rolling(p["bo_look"]).max()
    bo1 = up & (c > hi60) & (d["macd"] > d["macd_sig"]) & (d["macd"] > 0) & (d["rsi"] < 80)
    s["buy_bo60_v1"] = bo1
    s["buy_bo60_v2"] = bo1 & vol_ok & bullish & (d["overhead240"] <= p["overhead_max"])
    hi250 = c.shift(1).rolling(p["bo_long"]).max()
    s["buy_bo250"] = (c > hi250) & (c.shift(1) <= hi250.shift(1))            # 52주 종가 신고가 첫날
    s["buy_bo250_vol"] = s["buy_bo250"] & vol_ok & bullish

    # --- 매수: 눌림목
    pb = trend & (d["rsi"].rolling(5).min() < p["rsi_pb"])
    s["buy_pb_v1"] = pb & hist_turn
    st_cross = _cross_up(d["stk"], d["std"]) & (d["stk"].shift(1) < 30)
    bb_reclaim = _cross_up(c, d["bb_lo"])
    near = p["near"]
    support = ((d["Low"].rolling(3).min() <= d["bb_lo"].rolling(3).max())
               | ((c / d["ema50"] - 1).abs() <= near))
    if "poc" in d:
        support = support | ((c >= d["poc"] * (1 - near)) & (c <= d["poc"] * (1 + near + 0.02)))
    s["buy_pb_v2"] = pb & (hist_turn | st_cross | bb_reclaim) & support & (d["obv"] >= d["obv_ma60"])

    # --- 매수: 비교용 단일 지표
    s["buy_gc_20_60"] = _cross_up(d["sma20"], d["sma60"])
    s["buy_rsi30"] = _cross_up(d["rsi"], pd.Series(30.0, d.index))

    # --- 매수: 참고 교재 1단계 원형 (거래대금 1,000억 + 12% 장대양봉 + 1년 전고점 종가 돌파)
    if mkt is not None and mkt.get("surge_ret") and mcap is not None:
        hi240 = c.shift(1).rolling(240).max()
        lo_cap, hi_cap = mkt["surge_mcap"]
        s["buy_surge_book"] = ((c / c.shift(1) - 1 >= mkt["surge_ret"]) & (d["tv"] >= mkt["surge_tv"])
                               & (c > hi240) & (c > d["Open"]) & (mcap >= lo_cap) & (mcap <= hi_cap))

    # --- 매도
    ex60 = (c < d["sma60"]) & (d["macd"] < d["macd_sig"])
    s["sell_ma60_macd"] = ex60 & ~ex60.shift(1, fill_value=False)
    s["sell_below_ma120"] = _cross_up(tma, c)
    s["sell_dc_20_60"] = _cross_up(d["sma60"], d["sma20"])

    # --- 기준선용 상태
    s["state_uptrend"] = up
    return {k: v.fillna(False) for k, v in s.items()}
