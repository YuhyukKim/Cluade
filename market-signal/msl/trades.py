"""매수·매도 규칙의 거래 단위 검증: 승률(hit ratio), 손익비, 기대수익.

매수(진입) 후보 — 모두 t일 종가까지의 정보로 판정, t+1일 시가 체결
  E0 1차 선별 신규 편입(직전 20거래일 동안 미통과였다가 통과)   한국: 52주 고가 근접도 상위 20%, 미국: 가중 상대강도 상위 20%
  E1 E0 + 트렌드 템플릿 1~7번 통과
  E2 E0 + 최근 20거래일 안에 하루 -10% 이하 급락일 없음
  E3 E0 + 위험 국면 강세(jumpmodels 워크포워드 판정)
  E4 E1 + E2 + E3
매도(청산) 후보 — d일 종가로 판정, d+1일 시가 체결, 최대 250거래일 보유
  X0 120거래일 고정 보유
  X1 이탈: 선별 지표 백분위가 60 아래로 내려가거나 유니버스 하한에서 탈락
  X2 X1 또는 급락일(하루 -10% 이하)
  X3 X2 또는 손절(종가가 진입가 대비 -8%)
  X4 X2 또는 추적 손절(종가가 진입 후 최고 종가 대비 -20%)
임계값(60, -10%, -8%, -20%, 20일)은 사전에 정한 값이며 최적화하지 않았다.

승률 두 가지: 절대(비용 차감 수익률 > 0), 상대(진입일 유니버스 종목을 같은 기간 보유한 평균을 이김).
기저율: 매월 말 유니버스 종목을 무작위로 사서 120거래일 보유한 경우.
비용: 한국 왕복 0.33%(수수료·슬리피지·거래세), 미국 왕복 0.10%.
같은 종목의 거래가 겹칠 수 있다(이벤트별 독립 거래로 집계).

실행: python -m msl.trades KR   -> reports/trades_{market}.csv, reports/trade_list_{market}.csv
"""
import sys
import numpy as np
import pandas as pd
from . import config as C
from .factors import month_ends, panel
from .screen import CORE, features
from .validate import nw_t

COST = {"KR": 0.0033, "US": 0.0010}
MAXH, FIX, COOL = 250, 120, 20
ENTRY = {"E0": "신규 편입", "E1": "편입 + 템플릿 1~7", "E2": "편입 + 최근 20일 급락 없음", "E3": "편입 + 강세 국면", "E4": "편입 + 템플릿 + 급락 없음 + 강세 국면"}
EXIT = {"X0": "120일 고정", "X1": "이탈", "X2": "이탈·급락", "X3": "이탈·급락·손절 -8%", "X4": "이탈·급락·추적손절 -20%"}


def _first(cond, default):
    k = np.flatnonzero(cond)
    return int(k[0]) if len(k) else default


def stats(g, lagdiv=21):
    net, ex = g["net"].values, g["excess"].values
    win, loss = net[net > 0], net[net <= 0]
    m = g.groupby(g["entry_date"].dt.to_period("M"))["excess"].mean()
    lag = max(int(np.ceil(g["hold"].mean() / lagdiv)) - 1, 0)
    return dict(n=len(g), hit_abs=float((net > 0).mean()), hit_rel=float((ex > 0).mean()), mean_net=float(net.mean()),
                median_net=float(np.median(net)), mean_excess=float(ex.mean()), t_excess=float(nw_t(m.values, lag)) if len(m) > 12 else np.nan,
                avg_win=float(win.mean()) if len(win) else np.nan, avg_loss=float(loss.mean()) if len(loss) else np.nan,
                payoff=float(win.mean() / -loss.mean()) if len(win) and len(loss) else np.nan, avg_hold=float(g["hold"].mean()))


def run(market, out_dir="reports"):
    mkt = C.KR if market == "KR" else C.US
    px = panel(market)
    ft = features(px, mkt)
    close = px["close"]
    idx, cols = close.index, close.columns
    T = len(idx)
    OP = px["open"].where(px["open"].notna(), close).ffill(limit=260).values
    Cl = close.ffill(limit=5).values
    crash = (close.pct_change(fill_method=None) <= -0.10).values
    core = ft["rules"][CORE[market]].values
    pct = (ft["hi_pct"] if market == "KR" else ft["rs_pct"]).values
    tt7 = ft["rules"]["tt7"].values
    el = ft["el"].values
    st = pd.read_csv(f"{out_dir}/regime_states.csv", parse_dates=["date"]).set_index("date")[f"risk_{market}"]
    bull = (st.reindex(idx, method="ffill") == 0).values
    # 유니버스 동일가중 지수(시가-시가): g[d] = OP[d+1]/OP[d]-1, 전일 유니버스 기준
    with np.errstate(divide="ignore", invalid="ignore"):
        g = np.vstack([OP[1:] / OP[:-1] - 1, np.full((1, OP.shape[1]), np.nan)])
    elp = np.vstack([np.zeros((1, el.shape[1]), bool), el[:-1]])
    ru = np.nan_to_num(np.nanmean(np.where(elp, g, np.nan), axis=1))
    I = np.cumprod(1 + ru)
    cool = pd.DataFrame(core).rolling(COOL, min_periods=1).sum().shift(1).fillna(0).values == 0
    crash20 = pd.DataFrame(crash).rolling(COOL, min_periods=1).sum().values > 0
    t0, t1 = idx.searchsorted(pd.Timestamp(C.START)), T - 2 - MAXH
    new = core & cool
    new[:t0] = False
    new[t1 + 1:] = False
    cost = COST[market]
    rows, bench = [], {}
    for t, i in zip(*np.nonzero(new)):
        e_px = OP[t + 1, i]
        if not np.isfinite(e_px) or e_px <= 0:
            continue
        seg = slice(t + 1, t + MAXH + 1)
        c, p, cr = Cl[seg, i], pct[seg, i], crash[seg, i]
        out = (p < 60) | np.isnan(p)
        peak = np.maximum.accumulate(np.maximum(c, e_px))
        ks = {"X0": FIX - 1, "X1": _first(out, MAXH - 1), "X2": _first(out | cr, MAXH - 1),
              "X3": _first(out | cr | (c <= e_px * 0.92), MAXH - 1), "X4": _first(out | cr | (c <= peak * 0.80), MAXH - 1)}
        flags = {"E0": True, "E1": tt7[t, i], "E2": not crash20[t, i], "E3": bull[t]}
        flags["E4"] = flags["E1"] and flags["E2"] and flags["E3"]
        for x, k in ks.items():
            s = t + 1 + k                                   # 청산 판정일
            x_px = OP[s + 1, i]
            if not np.isfinite(x_px):
                continue
            gross = x_px / e_px - 1
            if (t, s) not in bench:                       # 같은 날 유니버스 종목을 같은 기간 보유했을 때의 평균(비용 차감)
                bench[(t, s)] = np.nanmean(np.where(el[t], OP[s + 1] / OP[t + 1] - 1, np.nan)) - cost
            rows.append((idx[t], cols[i], x, k + 1, gross - cost, gross - cost - bench[(t, s)], *[bool(flags[e]) for e in ENTRY]))
    tr = pd.DataFrame(rows, columns=["entry_date", "code", "exit", "hold", "net", "excess", *ENTRY])
    # 기저율: 매월 말 유니버스 종목을 사서 120일 보유
    base = []
    for d in month_ends(idx, C.START):
        t = idx.get_loc(d)
        if t > t1:
            break
        ok = el[t] & np.isfinite(OP[t + 1]) & np.isfinite(OP[t + FIX + 1])
        net = OP[t + FIX + 1, ok] / OP[t + 1, ok] - 1 - cost
        base.append(pd.DataFrame({"entry_date": d, "net": net, "excess": net - net.mean(), "hold": FIX}))
    base = pd.concat(base)
    is_end = pd.Timestamp(C.IS_END)
    res = []
    for per, f in (("전체", lambda d: d), ("표본 내 2015~2020", lambda d: d[d.entry_date <= is_end]), ("표본 외 2021~", lambda d: d[d.entry_date > is_end])):
        res.append(dict(market=market, period=per, entry="기저율", exit="X0", **stats(f(base))))
        for e in ENTRY:
            for x in EXIT:
                gsel = f(tr[(tr["exit"] == x) & tr[e]])
                if len(gsel) >= 30:
                    res.append(dict(market=market, period=per, entry=e, exit=x, **stats(gsel)))
    res = pd.DataFrame(res)
    res.to_csv(f"{out_dir}/trades_{market}.csv", index=False)
    tr.to_csv(f"{out_dir}/trade_list_{market}.csv", index=False)
    return res, tr


def hitmap(market, out_dir="reports", horizons=(20, 60, 120)):
    """어떤 특성의 종목에서 승률이 높은가: 매월 말 유니버스를 특성별로 나눠 h거래일 보유 승률을 잰다."""
    mkt = C.KR if market == "KR" else C.US
    px = panel(market)
    ft = features(px, mkt)
    close = px["close"]
    idx = close.index
    OP = px["open"].where(px["open"].notna(), close).ffill(limit=260).values
    el = ft["el"].values
    ret = close.pct_change(fill_method=None)
    rk = lambda x: x.where(ft["el"]).rank(axis=1, pct=True).values * 100
    vol_pct = rk(ret.rolling(60, min_periods=40).std())
    size_pct = rk(px["mcap"])
    turn_pct = rk(px["tv"].rolling(20, min_periods=15).mean() / px["mcap"])
    hi, rs = ft["hi_pct"].values, ft["rs_pct"].values
    crash20 = ((ret <= -0.10).rolling(COOL, min_periods=1).sum() > 0).values
    score = ft["score"].values
    q = lambda p, lo, hi_: (p >= lo) & (p < hi_ if hi_ < 100 else p <= 100)
    B = {"전체(기저율)": lambda t: np.ones(el.shape[1], bool)}
    for nm, p in (("52주 고가 근접도", hi), ("상대강도", rs), ("변동성(60일)", vol_pct), ("시가총액", size_pct), ("거래대금 회전율", turn_pct)):
        for j, (lo, hi_) in enumerate(((0, 20), (20, 40), (40, 60), (60, 80), (80, 100)), 1):
            B[f"{nm} {j}분위"] = (lambda t, p=p, lo=lo, hi_=hi_: q(p[t], lo, hi_))
    B["52주 고가 근접도 상위 10%"] = lambda t: hi[t] >= 90
    B["최근 20일 급락일 있음"] = lambda t: crash20[t]
    B["템플릿 0~3점"] = lambda t: score[t] <= 3
    B["템플릿 4~6점"] = lambda t: (score[t] >= 4) & (score[t] <= 6)
    B["템플릿 7~8점"] = lambda t: score[t] >= 7
    B["52주 고가 상위 20% + 변동성 하위 40%"] = lambda t: (hi[t] >= 80) & (vol_pct[t] < 40)
    B["52주 고가 상위 20% + 변동성 상위 40%"] = lambda t: (hi[t] >= 80) & (vol_pct[t] >= 60)
    B["상대강도 상위 20% + 변동성 하위 40%"] = lambda t: (rs[t] >= 80) & (vol_pct[t] < 40)
    cost = COST[market]
    rows = []
    for h in horizons:
        acc = {k: [] for k in B}
        for d in month_ends(idx, C.START):
            t = idx.get_loc(d)
            if t + h + 1 >= len(idx):
                break
            fwd = OP[t + h + 1] / OP[t + 1] - 1 - cost
            ok = el[t] & np.isfinite(fwd)
            bm, bh = fwd[ok].mean(), (fwd[ok] > 0).mean()
            for k, fn in B.items():
                m = ok & fn(t)
                if m.sum() >= 5:
                    x = fwd[m]
                    acc[k].append((d, m.sum(), (x > 0).mean(), (x > bm).mean(), x.mean() - bm, np.median(x), (x > 0).mean() - bh))
        lag = max(int(np.ceil(h / 21)) - 1, 0)
        for k, v in acc.items():
            a = pd.DataFrame(v, columns=["d", "n", "hit_abs", "hit_rel", "excess", "median", "hit_edge"])
            for per, sl in (("전체", a), ("표본 내", a[a.d <= pd.Timestamp(C.IS_END)]), ("표본 외", a[a.d > pd.Timestamp(C.IS_END)])):
                if len(sl) < 12:
                    continue
                rows.append(dict(market=market, h=h, period=per, bucket=k, months=len(sl), avg_n=sl.n.mean(), hit_abs=sl.hit_abs.mean(), hit_rel=sl.hit_rel.mean(),
                                 hit_edge=sl.hit_edge.mean(), hit_edge_t=nw_t(sl.hit_edge.values, lag), excess=sl.excess.mean(), excess_t=nw_t(sl.excess.values, lag), median_ret=sl["median"].mean()))
    out = pd.DataFrame(rows)
    out.to_csv(f"{out_dir}/hitmap_{market}.csv", index=False)
    return out


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[2] == "hitmap":
        pd.set_option("display.width", 250)
        o = hitmap(sys.argv[1])
        for h in (20, 120):
            print("h =", h)
            print(o[(o.h == h) & (o.period == "전체")].drop(columns=["market", "h", "period", "months"]).round(3).to_string(index=False))
        raise SystemExit
    pd.set_option("display.width", 250)
    r, tr = run(sys.argv[1])
    for per in r.period.unique():
        print(per)
        print(r[r.period == per].drop(columns=["market", "period"]).round(3).to_string(index=False))
