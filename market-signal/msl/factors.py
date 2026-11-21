"""연속형(순위형) 팩터 검증 — alphalens-reloaded 사용.

이벤트형 신호(msl/validate.py)와 달리, 모든 종목에 점수를 매겨 분위별 수익률과 정보계수(IC)를 본다.
- 팩터는 매월 마지막 거래일 종가까지의 데이터로 계산한다.
- 수익률은 '다음 거래일 시가 -> h거래일 뒤 시가'. 보유 중 상장폐지되면 마지막 가격으로 청산한 것으로 본다.
- 유니버스 하한(거래대금·시가총액)은 팩터 계산일 기준으로 적용한다.
- 분위 수익률은 같은 날 유니버스 평균을 뺀 값이다.

실행: python -m msl.factors KR   (또는 US)
"""
import contextlib
import io
import json
import sys
import warnings
import numpy as np
import pandas as pd
from . import config as C
from .validate import nw_t

PERIODS = (20, 60, 120, 250)
FACTOR_NAMES = {
    "mom_12_1": "12-1개월 모멘텀",
    "mom_6_1": "6-1개월 모멘텀",
    "high52": "52주 고가 근접도",
    "rs_w": "가중 상대강도(3·6·9·12개월)",
    "ma200_dist": "200일선 이격도",
    "rev_1m": "1개월 반전(최근 1개월 수익률의 음수)",
}


def panel(market, years=None):
    """날짜 x 종목 행렬: close, open, vol(거래량), tv(거래대금), mcap. years를 주면 한국은 그 연도 파일만 읽는다."""
    if market == "KR":
        from .marcap import adjust, read_raw
        a = adjust(read_raw(years))
        a = a[(a["Volume"] > 0) & (a["Open"] > 0)]
        px = {k: a.pivot(index="Date", columns="Code", values=v)
              for k, v in (("close", "Close"), ("open", "Open"), ("vol", "Volume"), ("tv", "Amount"), ("mcap", "Marcap"))}
        px["names"] = a.groupby("Code")["Name"].last()
    else:
        from .data import DATA, us_universe, load_us
        cl, op, vo, tv, mc, nm = {}, {}, {}, {}, {}, {}
        for code, name, shares, _, path in us_universe():
            d = load_us(code, path)
            cl[code], op[code], vo[code] = d["Close"], d["Open"], d["Volume"]
            tv[code], mc[code], nm[code] = d["Close"] * d["Volume"], d["Close"] * shares, name
        px = dict(close=pd.DataFrame(cl), open=pd.DataFrame(op), vol=pd.DataFrame(vo), tv=pd.DataFrame(tv),
                  mcap=pd.DataFrame(mc), names=pd.Series(nm))
    return px


def compute_factors(close):
    c = close.ffill(limit=5)
    r = lambda n: c / c.shift(n) - 1
    f = {
        "mom_12_1": c.shift(21) / c.shift(252) - 1,
        "mom_6_1": c.shift(21) / c.shift(126) - 1,
        "high52": c / c.rolling(252, min_periods=200).max(),
        "rs_w": 0.4 * r(63) + 0.2 * r(126) + 0.2 * r(189) + 0.2 * r(252),
        "ma200_dist": c / c.rolling(200, min_periods=160).mean() - 1,
        "rev_1m": -r(21),
    }
    return f


def eligible(px, mkt):
    tv20 = px["tv"].rolling(20, min_periods=15).mean()
    seasoned = px["close"].notna().rolling(240, min_periods=240).sum() >= 200    # 상장 후 약 1년이 지난 종목만
    return (tv20 >= mkt["min_tv20"]) & (px["mcap"] >= mkt["min_mcap"]) & seasoned


def month_ends(idx, start):
    s = pd.Series(idx, index=idx)
    me = s.groupby([idx.year, idx.month]).last().values
    return pd.DatetimeIndex(me[me >= np.datetime64(start)])[:-1]     # 진행 중인 마지막 달 제외


def run(market, out_dir="reports"):
    import alphalens as al
    mkt = C.KR if market == "KR" else C.US
    px = panel(market)
    close = px["close"]
    elig = eligible(px, mkt)
    # 체결가: 다음 거래일 시가. 상장폐지 뒤에는 마지막 가격을 유지(최대 260일)해 폐지 수익률을 포함한다.
    entry = px["open"].shift(-1)
    entry = entry.where(entry.notna(), close.shift(-1)).ffill(limit=260)
    dates = month_ends(close.index, C.START)
    facs = compute_factors(close)
    is_end = pd.Timestamp(C.IS_END)
    rows, qrows, series = [], [], {}
    for name, F in facs.items():
        f = F.loc[dates].where(elig.loc[dates]).stack(future_stack=True).dropna()
        f.index.names = ["date", "asset"]
        nobs = 0
        for h in PERIODS:                                   # 구간별로 따로 돌려, 긴 구간 때문에 최근 월이 버려지지 않게 한다
            with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
                warnings.simplefilter("ignore")
                fd = al.utils.get_clean_factor_and_forward_returns(f, entry, quantiles=5, periods=(h,), max_loss=1.0)
                ic = al.performance.factor_information_coefficient(fd)
                mq, _ = al.performance.mean_return_by_quantile(fd, by_date=True, demeaned=True)
                if h == PERIODS[0]:
                    to = al.performance.factor_rank_autocorrelation(fd, period=1)
            col = ic.columns[0]
            nobs = max(nobs, len(fd))
            lag = max(int(np.ceil(h / 21)) - 1, 0)
            top = mq[col].xs(5, level="factor_quantile").dropna()
            spread = (top - mq[col].xs(1, level="factor_quantile")).dropna()
            series[(name, h)] = top
            for per, sel in (("전체", slice(None)), ("표본 내 2015~2020", slice(None, is_end)), ("표본 외 2021~", slice(is_end, None))):
                i, sp, t = ic[col].loc[sel].dropna(), spread.loc[sel], top.loc[sel]
                rows.append(dict(market=market, factor=name, period=per, h=h, months=len(i),
                                 ic_mean=i.mean(), ic_t=nw_t(i.values, lag), ic_pos=(i > 0).mean(),
                                 top_excess=t.mean(), top_t=nw_t(t.values, lag),
                                 spread=sp.mean(), spread_t=nw_t(sp.values, lag)))
            q = mq[col].groupby(level="factor_quantile").mean()
            qrows.append(dict(market=market, factor=name, h=h, **{f"q{k}": q.get(k, np.nan) for k in range(1, 6)}))
        rows[-1]["rank_autocorr_1m"] = float(to.mean())
        print(f"{market} {name}: 관측 {nobs:,}", flush=True)
    res = pd.DataFrame(rows)
    res.to_csv(f"{out_dir}/factors_{market}.csv", index=False)
    pd.DataFrame(qrows).to_csv(f"{out_dir}/factor_quantiles_{market}.csv", index=False)
    top = pd.DataFrame({f"{k[0]}|{k[1]}": v for k, v in series.items()})
    top.index.name = "date"
    top.to_csv(f"{out_dir}/factor_top_quintile_{market}.csv")       # 과최적화 보정 입력
    meta = dict(market=market, months=len(dates), first=str(dates[0].date()), last=str(dates[-1].date()),
                avg_eligible=float(elig.loc[dates].sum(axis=1).mean()), alphalens=al.__version__)
    json.dump(meta, open(f"{out_dir}/factors_{market}_meta.json", "w"), ensure_ascii=False, indent=1)
    return res, meta


if __name__ == "__main__":
    mk = sys.argv[1] if len(sys.argv) > 1 else "KR"
    res, meta = run(mk)
    print(json.dumps(meta, ensure_ascii=False))
    x = res[res.period == "전체"]
    print(x[["factor", "h", "months", "ic_mean", "ic_t", "top_excess", "top_t", "spread", "spread_t"]].round(3).to_string(index=False))
