"""다종목 이벤트 스터디.

각 신호에 대해 '신호 다음 날 시가 매수 -> h거래일 뒤 종가'의 수익률을 구하고,
같은 날 유니버스(하한 통과 종목) 평균 수익률을 뺀 초과수익률로 평가한다.
- 유니버스 하한은 시점별로 적용한다(20일 평균 거래대금, 시가총액. 한국은 KRX 원자료, 미국은 근사).
- 상장폐지 종목은 보유 중 폐지되면 마지막 종가로 청산한 것으로 본다.
- 유의성: 신호 발생 월별 평균 초과수익률의 시계열에 Newey-West 표준오차를 쓴다.
"""
import json
import sys
from multiprocessing import Pool
import numpy as np
import pandas as pd
from . import config as C
from .data import kr_universe, us_universe, load_kr, load_us, calendar
from .indicators import add_indicators
from .signals import all_signals

H = np.array(C.HORIZONS)
_CAL = None
_MKT = None


def _init(market):
    global _CAL, _MKT
    _MKT = C.KR if market == "KR" else C.US
    _CAL = calendar(market)


def _fwd(o, c, delisted):
    n = len(c)
    F = np.full((n, len(H)), np.nan)
    ent = np.full(n, np.nan)
    ent[:-1] = o[1:]
    for j, h in enumerate(H):
        if n > h:
            F[:n - h, j] = c[h:] / ent[:n - h] - 1
        if delisted:                                    # 보유 중 상장폐지 -> 마지막 종가로 청산
            tail = np.arange(max(n - h, 0), n - 1)
            F[tail, j] = c[-1] / ent[tail] - 1
    return F


def _dedupe(pos, gap):
    keep, last = [], -10 ** 9
    for q in pos:
        if q - last >= gap:
            keep.append(q)
            last = q
    return np.array(keep, dtype=int)


def ladder_trade(o, h, l, c, i, target=0.04, tranches=5, max_days=20):
    """참고 교재 1단계 매매를 급등일(i) 한 건에 대해 모의한다.
    D+1 종가에 1차 매수, D+2부터 (D+1 종가 ~ D0 저가)를 등분한 지정가 분할매수,
    평단 +target 도달 시 일괄 청산, D0 저가 -4% 이탈 시 손절(같은 날이면 손절 우선), max_days 경과 시 종가 청산.
    반환: (투입금 대비 수익률, 배정예산 대비 수익률, 체결 차수, 보유일, 사유) 또는 None"""
    n = len(c)
    if i + 2 >= n or c[i + 1] <= l[i]:
        return None
    levels = np.linspace(c[i + 1], l[i], tranches)
    stop = l[i] * 0.96
    cost, sh, nxt = levels[0], 1.0 / levels[0], 1          # 차수당 예산 1
    spent = 1.0
    j = i + 2
    while j < n:
        if l[j] <= stop:
            px, why = min(o[j], stop), "stop"
        else:
            new = False
            while nxt < tranches and l[j] <= levels[nxt]:
                sh += 1.0 / min(o[j], levels[nxt])
                spent += 1.0
                nxt += 1
                new = True
            tgt = spent / sh * (1 + target)
            if h[j] >= tgt and not new:
                px, why = max(o[j], tgt), "target"
            elif j - (i + 1) >= max_days:
                px, why = c[j], "time"
            else:
                j += 1
                continue
        pnl = sh * px * (1 - 0.0033) - spent                # 왕복 비용 0.33%
        return pnl / spent, pnl / tranches, nxt, j - (i + 1), why
    return None


def worker(row):
    code, name, shares, delisted, path = row
    try:
        d = (load_kr if _MKT["name"] == "KR" else load_us)(code, path)
        if len(d) < 300:
            return None
        d = add_indicators(d)
        mcap = d["Marcap"] if "Marcap" in d else d["Close"] * shares
        sig = all_signals(d, C.P, _MKT, mcap)
        elig = ((d["tv20"] >= _MKT["min_tv20"]) & (mcap >= _MKT["min_mcap"])
                & (d.index >= C.START) & (np.arange(len(d)) >= 240)).values
        if not elig.any():
            return None
        F = _fwd(d["Open"].values, d["Close"].values, delisted)
        day = _CAL.get_indexer(d.index)
        ok = elig & (day >= 0)
        out = dict(code=code, day=day[ok].astype(np.int32), F=F[ok].astype(np.float32),
                   up=sig["state_uptrend"].values[ok], sig={})
        for k, v in sig.items():
            if k.startswith("state_"):
                continue
            pos = _dedupe(np.where(v.values & ok)[0], C.DEDUPE)
            if len(pos):
                out["sig"][k] = (day[pos].astype(np.int32), F[pos].astype(np.float32))
            if k == "buy_surge_book" and len(pos):
                o_, h_, l_, c_ = (d[x].values for x in ("Open", "High", "Low", "Close"))
                out["ladder"] = [(int(day[q]),) + t for q in pos if (t := ladder_trade(o_, h_, l_, c_, q)) is not None]
        return out
    except Exception as e:                                # 한 종목의 데이터 문제로 전체가 멈추지 않게 한다
        return dict(code=code, error=f"{type(e).__name__}: {e}")


def nw_t(x, lag):
    x = np.asarray(x, float)
    T = len(x)
    if T < 12:
        return np.nan
    e = x - x.mean()
    v = (e @ e) / T
    for k in range(1, min(lag, T - 1) + 1):
        v += 2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / T
    return x.mean() / np.sqrt(v / T) if v > 0 else np.nan


def run(market, out_dir="reports", procs=2):
    uni = kr_universe() if market == "KR" else us_universe()
    cal = calendar(market)
    nd = len(cal)
    days, Fs, ups, ev, ladder = [], [], [], {}, []
    n_ok, errs = 0, []
    with Pool(procs, initializer=_init, initargs=(market,)) as pool:
        for r in pool.imap_unordered(worker, uni, chunksize=20):
            if r is None:
                continue
            if "error" in r:
                errs.append(r)
                continue
            n_ok += 1
            days.append(r["day"]); Fs.append(r["F"]); ups.append(r["up"])
            ladder += r.get("ladder", [])
            for k, (dy, f) in r["sig"].items():
                ev.setdefault(k, [[], []])
                ev[k][0].append(dy)
                ev[k][1].append(f)
    day = np.concatenate(days); F = np.concatenate(Fs).astype(float); up = np.concatenate(ups)
    m = ~np.isnan(F)
    bs, bc = np.zeros((nd, len(H))), np.zeros((nd, len(H)))
    us_, uc = np.zeros((nd, len(H))), np.zeros((nd, len(H)))
    np.add.at(bs, day, np.where(m, F, 0)); np.add.at(bc, day, m)
    np.add.at(us_, day[up], np.where(m[up], F[up], 0)); np.add.at(uc, day[up], m[up])
    with np.errstate(invalid="ignore", divide="ignore"):
        base = np.where(bc > 0, bs / bc, np.nan)
        base_up = np.where(uc > 0, us_ / uc, np.nan)
    month = np.array(cal.year * 12 + cal.month)
    is_end = np.searchsorted(cal.values, np.datetime64(C.IS_END), side="right")
    periods = lambda dy: (("전체", np.ones(len(dy), bool)), ("표본 내 2015~2020", dy < is_end), ("표본 외 2021~", dy >= is_end))
    rows, coh_rows, ev_rows = [], [], []
    # 기준선: 하한 통과 종목-일 전체 (임의의 종목을 임의의 날에 샀을 때)
    exb = F - base[day]
    for per, mask in periods(day):
        for j, h in enumerate(H):
            v = m[mask, j]
            rows.append(dict(market=market, signal="기준(전체 종목-일)", period=per, h=int(h), n=int(v.sum()),
                             raw=float(F[mask, j][v].mean()), base=float(F[mask, j][v].mean()), excess=0.0,
                             cohort_excess=0.0, excess_vs_uptrend=np.nan,
                             median_excess=float(np.median(exb[mask, j][v])), hit=float((exb[mask, j][v] > 0).mean()),
                             months=0, t_nw=np.nan))
    for k in sorted(ev):
        dy = np.concatenate(ev[k][0])
        f = np.concatenate(ev[k][1]).astype(float)
        e = pd.DataFrame(np.hstack([f - base[dy], f]), columns=[f"ex{h}" for h in H] + [f"raw{h}" for h in H])
        e.insert(0, "date", cal[dy]); e.insert(0, "signal", k)
        ev_rows.append(e)
        for per, mask in periods(dy):
            for j, h in enumerate(H):
                x, b, bu = f[mask, j], base[dy[mask], j], base_up[dy[mask], j]
                v = ~np.isnan(x) & ~np.isnan(b)
                if v.sum() < 30:
                    continue
                ex = x[v] - b[v]
                cs = pd.Series(ex).groupby(month[dy[mask]][v]).mean().sort_index()
                cohort = cs.values
                if per == "전체":
                    coh_rows.append(pd.DataFrame(dict(signal=k, h=int(h), month=cs.index, excess=cohort)))
                rows.append(dict(market=market, signal=k, period=per, h=int(h), n=int(v.sum()),
                                 raw=float(x[v].mean()), base=float(b[v].mean()), excess=float(ex.mean()),
                                 cohort_excess=float(cohort.mean()),
                                 excess_vs_uptrend=float(np.nanmean(x[v] - bu[v])),
                                 median_excess=float(np.median(ex)), hit=float((ex > 0).mean()),
                                 months=int(len(cohort)), t_nw=float(nw_t(cohort, int(np.ceil(h / 21))))))
    res = pd.DataFrame(rows)
    res.to_csv(f"{out_dir}/validation_{market}.csv", index=False)
    coh = pd.concat(coh_rows)                             # 과최적화 보정(msl/overfit.py) 입력
    coh["month"] = [f"{m // 12 if m % 12 else m // 12 - 1}-{m % 12 or 12:02d}" for m in coh["month"]]
    coh.to_csv(f"{out_dir}/cohorts_{market}.csv", index=False)
    import os
    from .data import DATA
    pd.concat(ev_rows).to_parquet(os.path.join(DATA, f"events_{market}.parquet"))   # 국면 연동 분석 입력
    meta = dict(market=market, stocks_in_universe_file=len(uni), stocks_with_eligible_days=n_ok,
                eligible_stock_days=int(len(day)), errors=len(errs), error_examples=errs[:5],
                calendar=[str(cal[0].date()), str(cal[-1].date())],
                avg_eligible_per_day=float(bc[:, 0][bc[:, 0] > 0].mean()))
    if ladder:
        L = pd.DataFrame(ladder, columns=["day", "ret_invested", "ret_budget", "tranches", "days", "reason"])
        L["date"] = cal[L["day"].values]
        L.drop(columns="day").to_csv(f"{out_dir}/ladder_trades_{market}.csv", index=False)
        lad = {}
        for per, mask in periods(L["day"].values):
            g = L[mask]
            if len(g):
                lad[per] = dict(n=int(len(g)), win=float((g.ret_invested > 0).mean()),
                                avg_ret_invested=float(g.ret_invested.mean()), avg_ret_budget=float(g.ret_budget.mean()),
                                avg_win=float(g.ret_invested[g.ret_invested > 0].mean()),
                                avg_loss=float(g.ret_invested[g.ret_invested <= 0].mean()),
                                avg_days=float(g.days.mean()), avg_tranches=float(g.tranches.mean()),
                                reasons=g.reason.value_counts().to_dict())
        meta["ladder"] = lad
    json.dump(meta, open(f"{out_dir}/validation_{market}_meta.json", "w"), ensure_ascii=False, indent=1)
    return res, meta


if __name__ == "__main__":
    mk = sys.argv[1] if len(sys.argv) > 1 else "KR"
    res, meta = run(mk)
    print(json.dumps(meta, ensure_ascii=False, indent=1))
