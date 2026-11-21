"""
기술적 분석 복합 신호 로직 백테스트 (SK하이닉스 000660.KS, 삼성전자 005930.KS)

- 데이터: Yahoo Finance 일봉(액면분할·감자 반영 수정주가, 배당 미반영 = HTS 수정주가 차트와 같은 기준)
- 체결: t일 종가로 신호 판정 -> t+1일 시가 체결
- 비용: 매수·매도 수수료 0.015%, 슬리피지 편도 0.05%, 매도 시 거래세 0.20% (가정)
- 포지션: 롱 온리, 진입 시 전액 투입, 미보유 시 현금(이자 0)

전략
  BH    매수 후 보유
  MA    SMA20/60 골든·데드크로스
  RSI   RSI(14) 30 상향 돌파 매수 / 70 하향 이탈 매도
  MACD  MACD(12,26,9) 시그널 교차
  V1    복합 로직(추세 필터 + 돌파·눌림목 진입 + ATR 추적 손절·추세 이탈 청산), 고전 지표만
  V2    V1 + 거래량·캔들 위치·매물대·볼린저·스토캐스틱·EMA50·OBV 확인 (참고 교재 반영)
  SEL   12개 구성(필터 2 x 진입 3 x 청산 2) 중 표본 내(2004~2015) 샤프 평균이 가장 높은 구성
  N1    참고 교재 1단계 규칙(급등일 이후 5분할 매수, 평단 +4% 청산, D0 저가 -4% 손절)의 대형주 적용

실행: python3 ta_backtest.py <출력 폴더>   (pip install yfinance pandas numpy)
"""
import json
import sys
import numpy as np
import pandas as pd

COMM = 0.00015      # 수수료(편도)
SLIP = 0.0005       # 슬리피지(편도)
TAX = 0.0020        # 거래세(매도)
START = "2004-01-02"   # SK하이닉스 2003년 감자·거래정지 이후 + 지표 240일 워밍업


# ----------------------------------------------------------------------------- data
def load(ticker):
    import yfinance as yf
    df = yf.Ticker(ticker).history(start="2000-01-01", interval="1d", auto_adjust=False)
    df.index = df.index.tz_localize(None)
    df = df[["Open", "High", "Low", "Close", "Volume"]].copy()
    df = df[(df["Volume"] > 0) & (df["Close"] > 0) & (df["Open"] > 0)]
    if ticker == "000660.KS":
        df = df.loc["2002-12-27":]      # 그 이전은 감자 전 구간으로 제외
    return df


# ----------------------------------------------------------------------------- indicators
def rsi(close, n=14):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn)


def atr(df, n=14):
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def volume_profile(df, window=120, bins=20):
    """과거 window일 매물대. POC(최대 매물 가격대 중심)와 현재가 위 매물 비중을 돌려준다."""
    tp = ((df["High"] + df["Low"] + df["Close"]) / 3).values
    hi, lo, vol, close = df["High"].values, df["Low"].values, df["Volume"].values, df["Close"].values
    n = len(df)
    poc = np.full(n, np.nan)
    overhead = np.full(n, np.nan)
    for t in range(window - 1, n):
        s = t - window + 1
        pmin, pmax = lo[s:t + 1].min(), hi[s:t + 1].max()
        if pmax <= pmin:
            continue
        edges = np.linspace(pmin, pmax, bins + 1)
        idx = np.clip(np.digitize(tp[s:t + 1], edges) - 1, 0, bins - 1)
        hist = np.bincount(idx, weights=vol[s:t + 1], minlength=bins)
        mids = (edges[:-1] + edges[1:]) / 2
        poc[t] = mids[hist.argmax()]
        tot = hist.sum()
        overhead[t] = hist[mids > close[t]].sum() / tot if tot > 0 else np.nan
    return pd.Series(poc, df.index), pd.Series(overhead, df.index)


def add_indicators(df, p):
    c, v = df["Close"], df["Volume"]
    out = df.copy()
    for n in (5, 20, 60, 120, 200):
        out[f"sma{n}"] = c.rolling(n).mean()
    out["ema50"] = c.ewm(span=50, adjust=False, min_periods=50).mean()
    out["rsi"] = rsi(c, 14)
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    out["macd"] = macd
    out["macd_sig"] = macd.ewm(span=9, adjust=False).mean()
    out["hist"] = out["macd"] - out["macd_sig"]
    mid = c.rolling(20).mean()
    sd = c.rolling(20).std(ddof=0)
    out["bb_up"], out["bb_lo"] = mid + 2 * sd, mid - 2 * sd
    ll, hh = df["Low"].rolling(14).min(), df["High"].rolling(14).max()
    fastk = 100 * (c - ll) / (hh - ll)
    out["stk"] = fastk.rolling(3).mean()
    out["std"] = out["stk"].rolling(3).mean()
    out["atr"] = atr(df, 14)
    out["obv"] = (np.sign(c.diff()).fillna(0) * v).cumsum()
    out["obv_ma"] = out["obv"].rolling(20).mean()
    out["obv_ma60"] = out["obv"].rolling(60).mean()
    out["vratio"] = v / v.rolling(20).mean().shift(1)
    out["poc"], out["overhead"] = volume_profile(df, p["vp_window"], 20)
    out["poc240"], out["overhead240"] = volume_profile(df, 240, 20)
    rng = (df["High"] - df["Low"]).replace(0, np.nan)
    out["cloc"] = (c - df["Low"]) / rng
    return out


# ----------------------------------------------------------------------------- signals
DEFAULT = dict(trend_ma=120, bo_look=60, chand=3.0, vr=1.5, overhead_max=0.20,
               rsi_pb=40, near=0.03, vp_window=120,
               filters="V2",      # V1 = 고전 지표만 / V2 = 거래량·매물대·OBV·볼린저·스토캐스틱 확인 추가
               entries="both",    # both / BO(돌파만) / PB(눌림목만)
               exit="E60")        # E60 = 종가<60일선 & MACD<시그널 / E120 = 종가<120일선


def signals(d, p):
    """(눌림목 진입, 돌파 진입, 추세 청산) 불리언 시리즈를 돌려준다. 모두 t일 종가 기준."""
    c = d["Close"]
    tma = d[f"sma{p['trend_ma']}"]
    trend = (c > tma) & (d["sma60"] > tma)
    hist_turn = (d["hist"] > d["hist"].shift(1)) & (d["hist"].shift(1) <= d["hist"].shift(2))
    prior_high = c.shift(1).rolling(p["bo_look"]).max()
    pb = trend & (d["rsi"].rolling(5).min() < p["rsi_pb"])
    bo = (c > tma) & (c > prior_high) & (d["macd"] > d["macd_sig"]) & (d["macd"] > 0) & (d["rsi"] < 80)
    if p["filters"] == "V1":
        pb = pb & hist_turn
    else:
        st_cross = (d["stk"] > d["std"]) & (d["stk"].shift(1) <= d["std"].shift(1)) & (d["stk"].shift(1) < 30)
        bb_reclaim = (c > d["bb_lo"]) & (c.shift(1) <= d["bb_lo"].shift(1))
        near = p["near"]
        support = ((d["Low"].rolling(3).min() <= d["bb_lo"].rolling(3).max())          # 최근 3일 내 볼린저 하단 터치
                   | ((c / d["ema50"] - 1).abs() <= near)                              # 50일 지수이평 근접
                   | ((c >= d["poc"] * (1 - near)) & (c <= d["poc"] * (1 + near + 0.02))))  # 최대 매물대(POC) 근접
        accum = d["obv"] >= d["obv_ma60"]      # 눌림 중에도 OBV가 60일 평균 위 = 중기 매집 유지
        pb = pb & (hist_turn | st_cross | bb_reclaim) & support & accum
        bo = (bo & (d["vratio"] >= p["vr"]) & (c > d["Open"]) & (d["cloc"] >= 0.5)
              & (d["overhead240"] <= p["overhead_max"]))
    if p["exit"] == "E60":
        ex = (c < d["sma60"]) & (d["macd"] < d["macd_sig"])
        pb, bo = pb & ~ex, bo & ~ex            # 청산 조건이 이미 참인 날에는 진입하지 않는다
    else:
        ex = c < tma
    if p["entries"] == "BO":
        pb = pb & False
    elif p["entries"] == "PB":
        bo = bo & False
    return pb.fillna(False), bo.fillna(False), ex.fillna(False)


# ----------------------------------------------------------------------------- engine
def run_composite(d, p, start=START, end=None):
    """복합 로직 엔진: t 종가 판정 -> t+1 시가 체결. 추적 손절 = 진입 후 최고 종가 - chand*ATR."""
    pb, bo, ex_trend = signals(d, p)
    dd = d.loc[start:end]
    idx = dd.index
    o, c, a, lo = dd["Open"].values, dd["Close"].values, dd["atr"].values, dd["Low"].values
    pbv, bov, exv = pb.loc[idx].values, bo.loc[idx].values, ex_trend.loc[idx].values
    cash, sh = 1.0, 0.0
    eq = np.zeros(len(idx))
    trades = []
    pending = None        # ('buy', kind) or ('sell', reason)
    hh = init_stop = entry_px = np.nan
    entry_i = kind = None
    for i in range(len(idx)):
        if pending is not None:
            if pending[0] == "buy" and sh == 0:
                px = o[i] * (1 + SLIP)
                sh = cash / (px * (1 + COMM))
                cash = 0.0
                entry_px, entry_i, kind = px * (1 + COMM), i, pending[1]
                hh = c[i - 1]
                # 초기 손절: 돌파 진입은 돌파일 저가 -4%(교재 규칙), 눌림목 진입은 2*ATR
                init_stop = lo[i - 1] * 0.96 if kind == "BO" else c[i - 1] - 2 * a[i - 1]
            elif pending[0] == "sell" and sh > 0:
                px = o[i] * (1 - SLIP)
                net = px * (1 - COMM - TAX)
                cash = sh * net
                trades.append(dict(entry=str(idx[entry_i].date()), exit=str(idx[i].date()), kind=kind,
                                   reason=pending[1], ret=net / entry_px - 1, days=i - entry_i))
                sh = 0.0
            pending = None
        eq[i] = cash + sh * c[i]
        if i == len(idx) - 1:
            break
        if sh > 0:
            hh = max(hh, c[i])
            stop = max(hh - p["chand"] * a[i], init_stop)
            if c[i] < stop:
                pending = ("sell", "stop")
            elif exv[i]:
                pending = ("sell", "trend")
        else:
            if bov[i]:
                pending = ("buy", "BO")
            elif pbv[i]:
                pending = ("buy", "PB")
    open_pos = None
    if sh > 0:
        open_pos = dict(entry=str(idx[entry_i].date()), kind=kind, ret=c[-1] / entry_px - 1)
    return pd.Series(eq, idx), trades, open_pos


def run_simple(d, buy, sell, start=START, end=None):
    """단일 지표 벤치마크: buy/sell 불리언 시리즈, t 종가 판정 -> t+1 시가 체결."""
    dd = d.loc[start:end]
    idx = dd.index
    o, c = dd["Open"].values, dd["Close"].values
    b, s = buy.loc[idx].fillna(False).values, sell.loc[idx].fillna(False).values
    cash, sh, entry_px, entry_i = 1.0, 0.0, np.nan, None
    eq = np.zeros(len(idx))
    trades, pending = [], None
    for i in range(len(idx)):
        if pending == "buy" and sh == 0:
            px = o[i] * (1 + SLIP)
            sh, cash = cash / (px * (1 + COMM)), 0.0
            entry_px, entry_i = px * (1 + COMM), i
        elif pending == "sell" and sh > 0:
            net = o[i] * (1 - SLIP) * (1 - COMM - TAX)
            cash = sh * net
            trades.append(dict(entry=str(idx[entry_i].date()), exit=str(idx[i].date()), ret=net / entry_px - 1,
                               days=i - entry_i))
            sh = 0.0
        pending = None
        eq[i] = cash + sh * c[i]
        if sh > 0 and s[i]:
            pending = "sell"
        elif sh == 0 and b[i]:
            pending = "buy"
    return pd.Series(eq, idx), trades


def run_bh(d, start=START, end=None):
    dd = d.loc[start:end]
    px0 = dd["Open"].iloc[0] * (1 + SLIP) * (1 + COMM)
    return dd["Close"] / px0


def run_n1(d, start=START, end=None, ret_min=0.05, vr_min=2.0, look=120, target=0.04, tranches=5):
    """참고 교재 1단계 규칙의 대형주 적용.
    D0: 종가 look일 신고가 + 일간 수익률 ret_min 이상 + 거래량 20일 평균의 vr_min배 이상 + 양봉.
    D+1 종가에 1차 매수, D+2부터 (D+1 종가 ~ D0 저가)를 등분한 지정가 분할매수.
    청산: 평단 +target 지정가. 손절: D0 저가 -4%. 같은 날 둘 다 닿으면 손절 우선. 20거래일 경과 시 종가 청산.
    """
    c = d["Close"]
    d0 = ((c > c.shift(1).rolling(look).max()) & (c / c.shift(1) - 1 >= ret_min)
          & (d["vratio"] >= vr_min) & (c > d["Open"])).fillna(False)
    dd = d.loc[start:end]
    idx = dd.index
    o, h, l, cl = dd["Open"].values, dd["High"].values, dd["Low"].values, dd["Close"].values
    d0v = d0.loc[idx].values
    equity = 1.0
    eq = np.full(len(idx), np.nan)
    eq[0] = equity
    trades = []
    i, n = 0, len(idx)
    while i < n - 2:
        if not d0v[i]:
            i += 1
            continue
        d0_low, e1 = l[i], cl[i + 1]
        if e1 <= d0_low:            # D+1 종가가 D0 저가 이하이면 매매 구간이 성립하지 않음
            i += 1
            continue
        levels = np.linspace(e1, d0_low, tranches)
        stop = d0_low * 0.96
        budget = equity / tranches
        filled = [(e1 * (1 + SLIP) * (1 + COMM), budget)]     # (단가, 금액)
        nxt = 1
        j = i + 2
        exit_px = None
        while j < n:
            if l[j] <= stop:                                    # 손절 우선
                exit_px, reason = min(o[j], stop), "stop"
            else:
                new_fill = False
                while nxt < tranches and l[j] <= levels[nxt]:  # 분할 매수 체결
                    px = min(o[j], levels[nxt]) * (1 + SLIP) * (1 + COMM)
                    filled.append((px, budget))
                    nxt += 1
                    new_fill = True
                sh = sum(b / px for px, b in filled)
                tgt = sum(b for _, b in filled) / sh * (1 + target)
                # 같은 날 추가 매수와 목표가 도달이 겹치면 순서를 알 수 없으므로 청산은 다음 날로 미룬다(보수적)
                if h[j] >= tgt and not new_fill:
                    exit_px, reason = max(o[j], tgt), "target"
                elif j - (i + 1) >= 20:
                    exit_px, reason = cl[j], "time"
            if exit_px is not None or j == n - 1:
                if exit_px is None:
                    exit_px, reason = cl[j], "open"
                sh = sum(b / px for px, b in filled)
                invested = sum(b for _, b in filled)
                proceeds = sh * exit_px * (1 - SLIP) * (1 - COMM - TAX)
                pnl = proceeds - invested
                trades.append(dict(d0=str(idx[i].date()), exit=str(idx[j].date()), reason=reason,
                                   tranches=len(filled), ret=proceeds / invested - 1, ret_on_equity=pnl / equity,
                                   days=j - (i + 1)))
                equity += pnl
                eq[j] = equity
                break
            j += 1
        i = j + 1
    return pd.Series(eq, idx).ffill(), trades


# ----------------------------------------------------------------------------- metrics
def metrics(eq, trades=None):
    eq = eq.dropna()
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    r = eq.pct_change().dropna()
    cagr = eq.iloc[-1] ** (1 / yrs) - 1          # 모든 자산 곡선은 초기 자본 1 기준
    mdd = (eq / eq.cummax() - 1).min()
    vol = r.std() * np.sqrt(252)
    out = dict(total=eq.iloc[-1] - 1, cagr=cagr, mdd=mdd, vol=vol,
               sharpe=(r.mean() * 252) / vol if vol > 0 else np.nan,
               calmar=cagr / abs(mdd) if mdd < 0 else np.nan,
               exposure=float((r != 0).mean()))
    if trades is not None:
        rets = np.array([t["ret"] for t in trades])
        out["n"] = len(rets)
        if len(rets):
            w, lz = rets[rets > 0], rets[rets <= 0]
            out.update(win=len(w) / len(rets), avg_win=w.mean() if len(w) else 0.0,
                       avg_loss=lz.mean() if len(lz) else 0.0, avg=rets.mean(),
                       pf=(w.sum() / -lz.sum()) if len(lz) and lz.sum() < 0 else np.nan,
                       avg_days=float(np.mean([t["days"] for t in trades])))
    return {k: (None if isinstance(v, float) and np.isnan(v) else float(v) if isinstance(v, (np.floating, float)) else v)
            for k, v in out.items()}


def all_strategies(d, p, start=START, end=None):
    c = d["Close"]
    res = {}
    res["BH"] = (run_bh(d, start, end), None, None)
    gc = (d["sma20"] > d["sma60"]) & (d["sma20"].shift(1) <= d["sma60"].shift(1))
    dc = (d["sma20"] < d["sma60"]) & (d["sma20"].shift(1) >= d["sma60"].shift(1))
    res["MA"] = run_simple(d, gc, dc, start, end) + (None,)
    rb = (d["rsi"] > 30) & (d["rsi"].shift(1) <= 30)
    rs = (d["rsi"] < 70) & (d["rsi"].shift(1) >= 70)
    res["RSI"] = run_simple(d, rb, rs, start, end) + (None,)
    mb = (d["macd"] > d["macd_sig"]) & (d["macd"].shift(1) <= d["macd_sig"].shift(1))
    ms = (d["macd"] < d["macd_sig"]) & (d["macd"].shift(1) >= d["macd_sig"].shift(1))
    res["MACD"] = run_simple(d, mb, ms, start, end) + (None,)
    res["V1"] = run_composite(d, dict(p, filters="V1"), start, end)
    res["V2"] = run_composite(d, dict(p, filters="V2"), start, end)
    res["N1"] = run_n1(d, start, end) + (None,)
    return res


def breakdown(trades):
    t = pd.DataFrame(trades)
    out = {}
    for col in ("kind", "reason"):
        out[col] = {k: dict(n=int(len(g)), win=float((g.ret > 0).mean()), avg=float(g.ret.mean()))
                    for k, g in t.groupby(col)}
    return out


def event_study(d, p, start=START):
    """신호 발생 후 선행 수익률(다음 날 시가 진입 기준). 10거래일 내 중복 신호는 첫 신호만 센다."""
    c, o = d["Close"], d["Open"]
    pb1, bo1, ex1 = signals(d, dict(p, filters="V1", exit="E120"))
    pb2, bo2, _ = signals(d, dict(p, filters="V2", exit="E120"))
    x = lambda a, b: (a > b) & (a.shift(1) <= b.shift(1))
    sigs = [("기준(전체 거래일)", None, "base"),
            ("이평 골든크로스(20/60)", x(d["sma20"], d["sma60"]), "buy"),
            ("RSI 30 상향 돌파", x(d["rsi"], pd.Series(30.0, d.index)), "buy"),
            ("MACD 시그널 상향 교차", x(d["macd"], d["macd_sig"]), "buy"),
            ("V1 눌림목", pb1, "buy"), ("V1 돌파", bo1, "buy"), ("V2 눌림목", pb2, "buy"), ("V2 돌파", bo2, "buy"),
            ("이평 데드크로스(20/60)", x(d["sma60"], d["sma20"]), "sell"),
            ("RSI 70 하향 이탈", x(pd.Series(70.0, d.index), d["rsi"]), "sell"),
            ("MACD 시그널 하향 교차", x(d["macd_sig"], d["macd"]), "sell"),
            ("60일선 이탈 + MACD 약세", ((c < d["sma60"]) & (d["macd"] < d["macd_sig"])), "sell"),
            ("120일선 하향 이탈", x(d[f"sma{p['trend_ma']}"], c), "sell")]
    rows = []
    for name, s, side in sigs:
        if s is None:
            mask = pd.Series(True, d.loc[start:].index)
        else:
            s = s.loc[start:].fillna(False)
            keep, last = [], -99
            for q in np.where(s.values)[0]:
                if q - last >= 10:
                    keep.append(q)
                    last = q
            mask = pd.Series(False, s.index)
            mask.iloc[keep] = True
        r = dict(signal=name, side=side, n=int(mask.sum()))
        for h in (5, 20, 60):
            f = (c.shift(-h) / o.shift(-1) - 1).loc[start:][mask].dropna()
            r[f"m{h}"], r[f"w{h}"] = float(f.mean()), float((f > 0).mean())
        rows.append(r)
    return rows


CONFIGS = [dict(filters=f, entries=e, exit=x) for f in ("V1", "V2") for e in ("both", "BO", "PB") for x in ("E60", "E120")]
IS_END, OOS_START = "2015-12-30", "2016-01-04"


def cfg_name(cf):
    return f"{cf['filters']}-{cf['entries']}-{cf['exit']}"


if __name__ == "__main__":
    out_dir = sys.argv[1] if len(sys.argv) > 1 else "."
    import os
    os.makedirs(out_dir, exist_ok=True)
    tickers = {"SK하이닉스": "000660.KS", "삼성전자": "005930.KS"}
    periods = {"full": (START, None), "is": (START, IS_END), "oos": (OOS_START, None), "y5": ("2021-11-22", None)}
    data, summary = {}, {}
    for name, tk in tickers.items():
        raw = load(tk)
        raw.to_csv(f"{out_dir}/{tk}_daily.csv")
        data[name] = add_indicators(raw, DEFAULT)
        summary[name] = {"data": dict(first=str(raw.index[0].date()), last=str(raw.index[-1].date()), rows=len(raw))}

    # 1) 12개 구성(필터 2 x 진입 3 x 청산 2)을 표본 내(2004~2015)에서 고르고 표본 외(2016~)에서 확인
    grid = []
    for cf in CONFIGS:
        row = dict(config=cfg_name(cf))
        for name, d in data.items():
            for per, (s_, e_) in periods.items():
                eq, tr, _ = run_composite(d, dict(DEFAULT, **cf), s_, e_)
                m = metrics(eq, tr)
                for k in ("cagr", "mdd", "sharpe", "n"):
                    row[f"{name}_{per}_{k}"] = m.get(k)
        row["is_sharpe_avg"] = float(np.mean([row[f"{n_}_is_sharpe"] for n_ in data]))
        row["oos_sharpe_avg"] = float(np.mean([row[f"{n_}_oos_sharpe"] for n_ in data]))
        grid.append(row)
    g = pd.DataFrame(grid).sort_values("is_sharpe_avg", ascending=False)
    g.to_csv(f"{out_dir}/config_selection.csv", index=False)
    best = next(cf for cf in CONFIGS if cfg_name(cf) == g.iloc[0]["config"])
    summary["_selection"] = dict(selected=cfg_name(best), table=g.to_dict("records"))
    SEL = dict(DEFAULT, **best)

    for name, tk in tickers.items():
        d = data[name]
        for label, (s_, e_) in periods.items():
            res = all_strategies(d, DEFAULT, s_, e_)
            res["SEL"] = run_composite(d, SEL, s_, e_)
            summary[name][label] = {k: metrics(v[0], v[1]) for k, v in res.items()}
            if label == "full":
                eqs = pd.DataFrame({k: v[0] for k, v in res.items()})
                eqs.to_csv(f"{out_dir}/{tk}_equity.csv")
                eqs.resample("ME").last().to_csv(f"{out_dir}/{tk}_equity_monthly.csv")
                pd.DataFrame(res["SEL"][1]).to_csv(f"{out_dir}/{tk}_trades_selected.csv", index=False)
                pd.DataFrame(res["N1"][1]).to_csv(f"{out_dir}/{tk}_trades_N1.csv", index=False)
                summary[name]["open"] = res["SEL"][2]
                summary[name]["breakdown"] = breakdown(res["SEL"][1])
                summary[name]["event"] = event_study(d, DEFAULT)
                pb, bo, ex = signals(d, SEL)
                summary[name]["recent_signals"] = dict(
                    last_bo=str(bo[bo].index[-1].date()) if bo.any() else None,
                    last_pb=str(pb[pb].index[-1].date()) if pb.any() else None,
                    exit_now=bool(ex.iloc[-1]))
                last = d.iloc[-1]
                summary[name]["latest"] = {k: float(last[k]) for k in
                                           ("Close", "sma20", "sma60", "sma120", "ema50", "rsi", "macd", "macd_sig",
                                            "hist", "bb_up", "bb_lo", "stk", "std", "atr", "vratio", "poc",
                                            "overhead", "overhead240", "obv", "obv_ma", "obv_ma60")}
        # 2) 선택 구성의 파라미터 민감도
        sens = []
        for tm in (120, 200):
            for bl in (50, 60, 120):
                for ch in (2.5, 3.0, 3.5):
                    for vr in (1.5, 2.0):
                        eq, tr, _ = run_composite(d, dict(SEL, trend_ma=tm, bo_look=bl, chand=ch, vr=vr))
                        m = metrics(eq, tr)
                        sens.append(dict(trend_ma=tm, bo_look=bl, chand=ch, vr=vr, cagr=m["cagr"], mdd=m["mdd"],
                                         sharpe=m["sharpe"], n=m["n"]))
        sg = pd.DataFrame(sens)
        sg.to_csv(f"{out_dir}/{tk}_sensitivity_selected.csv", index=False)
        summary[name]["sens"] = dict(n=len(sg), cagr_min=sg.cagr.min(), cagr_med=sg.cagr.median(), cagr_max=sg.cagr.max(),
                                     mdd_worst=sg.mdd.min(), mdd_med=sg.mdd.median(), mdd_best=sg.mdd.max(),
                                     sharpe_min=sg.sharpe.min(), sharpe_med=sg.sharpe.median(),
                                     sharpe_max=sg.sharpe.max())
    json.dump(summary, open(f"{out_dir}/summary.json", "w"), ensure_ascii=False, indent=1, default=float)
    print("selected:", summary["_selection"]["selected"])
