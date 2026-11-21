"""국면 판정 — 통계적 점프 모형(jumpmodels) 사용.

두 층으로 판정한다.
  1) 위험 국면(강세/약세): KOSPI, S&P 500 각각. 지수 수익률에서 만든 특징(반감기 5·20·60일의 평균수익률,
     하방편차, 소르티노 비율 — jumpmodels 예제와 같은 구성)으로 2상태 점프 모형을 맞춘다.
  2) 성장 x 물가 4국면: 시장가격에서 뽑은 성장 대용치(구리/금, 경기소비재/필수소비재, 하이일드/국채)와
     물가 대용치(물가채/국채, 원자재지수, 유가)의 합성 수익률 각각에 2상태 점프 모형을 맞춰 2x2로 조합한다.
     (FRED·ECOS 거시지표는 이 실행 환경에서 막혀 있어 시장가격 대용치를 쓴다.)

검증 방식(워크포워드): 매년 초 그때까지의 자료로만 다시 맞추고, 그 해는 온라인 추론(predict_online)으로 판정한다.
전환 벌점 λ는 재적합 때마다 직전 5년을 검증 구간으로 삼아 고른다(그 이전 자료로 맞춘 모형의 온라인 판정으로
'상태 0일 때만 보유'했을 때 샤프가 가장 높은 λ). 고정 λ 결과는 민감도 표로 따로 낸다.
판정은 t일 종가까지의 자료만 쓰며, 성과 계산에서는 t+1일 종가에 포지션을 바꾼 것으로 본다(1일 지연).

실행: python -m msl.regime            (data/macro_px.parquet 필요: scripts/fetch_macro.py)
"""
import json
import os
import warnings
import numpy as np
import pandas as pd
from jumpmodels.jump import JumpModel
from jumpmodels.preprocess import DataClipperStd, StandardScalerPD
from .validate import nw_t

DATA = os.environ.get("MSL_DATA", "data")
LAMBDAS = (0.0, 10.0, 30.0, 50.0, 100.0)   # 전환 벌점 후보. 0이면 전환 억제가 없는 단순 군집과 같다
VAL_DAYS = 1260                    # λ 선택용 검증 구간(직전 5년)
COST = 0.001                       # 전환 1회당 편도 비용 0.1%
RISK = {"KR": "^KS11", "US": "^GSPC"}
GROWTH = (("HG=F", "GC=F"), ("XLY", "XLP"), ("HYG", "IEF"))
INFL = (("TIP", "IEF"), ("DBC", None), ("CL=F", None))
REGIME4 = {(0, 1): "골디락스(성장↑ 물가↓)", (0, 0): "리플레이션(성장↑ 물가↑)",
           (1, 0): "스태그플레이션(성장↓ 물가↑)", (1, 1): "디플레이션(성장↓ 물가↓)"}


def load_px():
    return pd.read_parquet(f"{DATA}/macro_px.parquet")


def risk_features(ret):
    f = {}
    for hl in (5, 20, 60):
        m = ret.ewm(halflife=hl).mean()
        dd = np.sqrt(np.minimum(ret, 0.0).pow(2).ewm(halflife=hl).mean())
        f[f"ret_{hl}"], f[f"ddlog_{hl}"], f[f"sortino_{hl}"] = m, np.log(dd), m / dd
    return pd.DataFrame(f).replace([np.inf, -np.inf], np.nan).iloc[60:].dropna()


def composite(px, pairs):
    """대용치들의 일간 로그수익률을 각자의 과거 1년 변동성으로 나눠 평균한 합성 수익률."""
    zs = []
    for a, b in pairs:
        s = px[a] / px[b] if b else px[a]
        r = np.log(s.where(s > 0)).diff()
        zs.append(r / r.rolling(252, min_periods=126).std().shift(1))
    return pd.concat(zs, axis=1).mean(axis=1, skipna=True).dropna()


def trend_features(ret):
    f = {f"m_{hl}": ret.ewm(halflife=hl).mean() for hl in (20, 60, 120)}
    return pd.DataFrame(f).iloc[120:].dropna()


def _fit_predict(tr, ret, lam, ctx):
    clip, sc = DataClipperStd(mul=3.0), StandardScalerPD()
    trp = sc.fit_transform(clip.fit_transform(tr))
    jm = JumpModel(n_components=2, jump_penalty=lam, cont=False, random_state=0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        jm.fit(trp, ret.reindex(trp.index), sort_by="cumret")
        lab = jm.predict_online(sc.transform(clip.transform(ctx)))
    return pd.Series(np.asarray(lab), index=ctx.index).astype(int)


def walk_forward(X, ret, first_test_year, min_train=2000, only_last=False):
    """매년 초 재적합 + 그 해 온라인 추론. 상태 0 = 수익률이 높은 쪽.
    반환: {λ: 상태 시리즈} (고정 λ별), 'cv' 키에는 검증 구간에서 고른 λ를 쓴 상태 시리즈, 그리고 연도별 선택 λ."""
    out = {lam: [] for lam in LAMBDAS}
    out["cv"] = []
    chosen = {}
    years = [y for y in sorted(set(X.index.year)) if y >= first_test_year]
    for y in (years[-1:] if only_last else years):                    # only_last: 올해 판정만(일일 스캐너용)
        tr, te = X[X.index < f"{y}-01-01"], X[X.index.year == y]
        if len(tr) < min_train or te.empty:
            continue
        ctx = pd.concat([tr.iloc[-250:], te])                         # 연초에 직전 상태가 이어지도록 직전 250일을 붙여 추론
        sub, val = tr.iloc[:-VAL_DAYS], tr.iloc[-VAL_DAYS:]
        score = {}
        for lam in LAMBDAS:
            out[lam].append(_fit_predict(tr, ret, lam, ctx).loc[te.index])
            if len(sub) >= 500:
                sv = _fit_predict(sub, ret, lam, pd.concat([sub.iloc[-250:], val])).loc[val.index]
                sh = perf(ret.reindex(val.index), sv)["sharpe"]
                score[lam] = -np.inf if not np.isfinite(sh) else sh
        best = max(score, key=score.get) if score else 50.0
        chosen[y] = best
        out["cv"].append(out[best][-1])
    return {k: pd.concat(v) for k, v in out.items()}, chosen


def perf(ret, state=None, cost=COST):
    """state가 0(강세)인 날만 보유(1일 지연). state=None이면 매수 후 보유."""
    r = ret.copy()
    sw = 0
    if state is not None:
        pos = (state == 0).astype(float).shift(2).reindex(r.index).fillna(0.0)
        chg = pos.diff().abs().fillna(0.0)
        r = r * pos - chg * cost
        sw = int(chg.sum())
        expo = float(pos.mean())
    else:
        expo = 1.0
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    vol = r.std() * np.sqrt(252)
    return dict(cagr=float(eq.iloc[-1] ** (1 / yrs) - 1), vol=float(vol), sharpe=float(r.mean() * 252 / vol) if vol > 0 else np.nan,
                mdd=float((eq / eq.cummax() - 1).min()), switches_per_year=sw / yrs, exposure=expo)


def spells(state):
    chg = (state != state.shift()).cumsum()
    return state.groupby(chg).size()


def _task(name, only_last=False):
    px = load_px()
    if name in RISK:
        p = px[RISK[name]].dropna()
        ret = p.pct_change().dropna()
        X = risk_features(ret)
        return name, ret, *walk_forward(X, ret, X.index[0].year + 10, only_last=only_last)
    c = composite(px, GROWTH if name == "growth" else INFL)
    X = trend_features(c)
    return name, c, *walk_forward(X, c, X.index[0].year + 8, only_last=only_last)


def _latest(states):
    latest = {}
    for k, s in states.items():
        s = s.dropna()
        v = s.iloc[-1]
        label = v if k == "regime4" else (("강세", "약세") if k.startswith("risk") else ("상승", "하락"))[int(v)]
        latest[k] = dict(date=str(s.index[-1].date()), state=label, days_in_state=int(spells(s).iloc[-1]))
    return latest


def nowcast(out_dir="reports/scan"):
    """오늘의 국면만 빠르게 판정한다(일일 스캐너용): 작년 말까지의 자료로 맞추고 올해는 온라인 추론.
    '며칠째'는 올해 들어서의 일수만 센다(연초 이전부터 이어진 국면이면 실제는 더 길다)."""
    states, lam = {}, {}
    for name in list(RISK) + ["growth", "infl"]:
        _, _, st, chosen = _task(name, only_last=True)
        states[name if name in ("growth", "infl") else f"risk_{name}"] = st["cv"]
        lam[name] = chosen
    g, i = states["growth"].align(states["infl"], join="inner")
    states["regime4"] = pd.Series([REGIME4[(a, b)] for a, b in zip(g.values, i.values)], index=g.index)
    out = dict(latest=_latest(states), lambda_used=lam)
    os.makedirs(out_dir, exist_ok=True)
    json.dump(out, open(f"{out_dir}/regime_latest.json", "w"), ensure_ascii=False, indent=1)
    return out


def run(out_dir="reports", procs=2):
    from multiprocessing import Pool
    px = load_px()
    with Pool(procs) as pool:
        done = {r[0]: r[1:] for r in pool.imap_unordered(_task, list(RISK) + ["growth", "infl"])}
    res = dict(cost_per_switch=COST, lambda_grid=list(LAMBDAS))
    states, rows = {}, []
    # ---- 1) 위험 국면
    for mk, tk in RISK.items():
        ret, st, chosen = done[mk]
        s = st["cv"]
        r_te = ret.loc[s.index[0]:]
        rows.append(dict(market=mk, model="점프 모형 (λ 검증 선택)", **perf(r_te, s)))
        for lam in LAMBDAS:
            rows.append(dict(market=mk, model=f"점프 모형 λ={lam:g} 고정", **perf(r_te, st[lam])))
        p = px[tk].dropna()
        ma = (p > p.rolling(200).mean()).map({True: 0, False: 1}).loc[r_te.index[0]:]
        rows.append(dict(market=mk, model="200일선 규칙", **perf(r_te, ma)))
        rows.append(dict(market=mk, model="매수 후 보유", **perf(r_te)))
        states[f"risk_{mk}"] = s
        nxt = ret.shift(-2).reindex(s.index)                       # 1일 지연 뒤의 하루 수익률
        res[f"risk_{mk}"] = dict(
            ticker=tk, oos=[str(s.index[0].date()), str(s.index[-1].date())], lambda_by_year=chosen,
            bear_share=float((s == 1).mean()), avg_spell_days=float(spells(s).mean()),
            ann_ret_bull=float(nxt[s == 0].mean() * 252), ann_ret_bear=float(nxt[s == 1].mean() * 252),
            ann_vol_bull=float(nxt[s == 0].std() * np.sqrt(252)), ann_vol_bear=float(nxt[s == 1].std() * np.sqrt(252)))
    # ---- 2) 성장 x 물가
    per_year = lambda x: float((x.diff().abs() > 0).sum() / (len(x) / 252))
    for name in ("growth", "infl"):
        c, st, chosen = done[name]
        s = st["cv"]
        states[name] = s
        naive = (c.rolling(126).sum() < 0).astype(int).reindex(s.index)   # 비교: 6개월 모멘텀 부호 규칙
        nxt = c.shift(-2).reindex(s.index)
        res[name] = dict(oos=[str(s.index[0].date()), str(s.index[-1].date())], lambda_by_year=chosen,
                         switches_per_year_jump=per_year(s), switches_per_year_lambda0=per_year(st[0.0]),
                         switches_per_year_sign_rule=per_year(naive), agreement_with_sign_rule=float((s == naive).mean()),
                         next_day_composite_up=float(nxt[s == 0].mean()), next_day_composite_down=float(nxt[s == 1].mean()))
    g, i = states["growth"].align(states["infl"], join="inner")
    reg4 = pd.Series([REGIME4[(a, b)] for a, b in zip(g.values, i.values)], index=g.index)
    states["regime4"] = reg4
    assets = {"S&P 500": "^GSPC", "KOSPI": "^KS11", "미 장기국채(TLT)": "TLT", "원자재(DBC)": "DBC", "금": "GC=F", "달러/원": "KRW=X"}
    sp4 = spells(reg4)
    tab = []
    for nm in REGIME4.values():
        sel = reg4 == nm
        row = dict(regime=nm, share=float(sel.mean()), spells=int((reg4.groupby((reg4 != reg4.shift()).cumsum()).first() == nm).sum()))
        for an, tk in assets.items():
            nxt = px[tk].ffill().pct_change().shift(-2).reindex(reg4.index)
            row[an] = float(nxt[sel].mean() * 252) if sel.any() else np.nan
        tab.append(row)
    res["regime4"] = dict(oos=[str(reg4.index[0].date()), str(reg4.index[-1].date())],
                          switches_per_year=float((reg4 != reg4.shift()).sum() / (len(reg4) / 252)),
                          avg_spell_days=float(sp4.mean()))
    r4 = pd.DataFrame(tab)
    r4.to_csv(f"{out_dir}/regime4_asset_returns.csv", index=False)
    pd.DataFrame(rows).to_csv(f"{out_dir}/regime_risk_performance.csv", index=False)
    st = pd.DataFrame({k: v for k, v in states.items()})
    st.index.name = "date"
    st.to_csv(f"{out_dir}/regime_states.csv")
    res["latest"] = _latest(states)
    json.dump(res, open(f"{out_dir}/regime.json", "w"), ensure_ascii=False, indent=1)
    return res, pd.DataFrame(rows), r4


def link_signals(market, out_dir="reports", hs=(20, 60, 120)):
    """신호 발생일의 위험 국면별 신호 성과(초과·원수익률)."""
    st = pd.read_csv(f"{out_dir}/regime_states.csv", parse_dates=["date"]).set_index("date")[f"risk_{market}"].dropna()
    ev = pd.read_parquet(f"{DATA}/events_{market}.parquet")
    ev = ev[ev.signal.str.startswith("buy_")]
    ev["state"] = st.reindex(ev["date"]).values
    ev = ev.dropna(subset=["state"])
    rows = []
    for (sig, s), g in ev.groupby(["signal", "state"]):
        row = dict(market=market, signal=sig, regime="강세" if s == 0 else "약세", n=len(g))
        for h in hs:
            m = g.groupby(g["date"].dt.to_period("M"))[[f"ex{h}", f"raw{h}"]].mean().dropna()
            row[f"ex{h}"], row[f"raw{h}"] = float(m[f"ex{h}"].mean()), float(m[f"raw{h}"].mean())
            row[f"ex{h}_t"] = float(nw_t(m[f"ex{h}"].values, int(np.ceil(h / 21)) - 1))
        rows.append(row)
    out = pd.DataFrame(rows)
    out.to_csv(f"{out_dir}/regime_signal_link_{market}.csv", index=False)
    return out


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "nowcast":
        print(json.dumps(nowcast(), ensure_ascii=False, indent=1))
        raise SystemExit
    res, risk, r4 = run()
    pd.set_option("display.width", 220)
    print(json.dumps({k: v for k, v in res.items()}, ensure_ascii=False, indent=1))
    print(risk.round(3).to_string(index=False))
    print(r4.round(3).to_string(index=False))
    for mk in ("KR", "US"):
        if os.path.exists(f"{DATA}/events_{mk}.parquet"):
            print(link_signals(mk).round(3).to_string(index=False))
