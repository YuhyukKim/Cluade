"""일일 스캐너와 스캐너 규칙 검증.

구조는 RyanJHamby/stock-screener(매일 전 종목 스캔: 트렌드 템플릿 8조건 + 상대강도 + 거래량 돌파)를 참고했고,
조건 정의는 Minervini의 트렌드 템플릿을 따른다. 상대강도(RS)는 IBD 등급 대신 유니버스 안의 백분위로 직접 계산한다.

  트렌드 템플릿
   1) 종가 > 150일선, 200일선        2) 150일선 > 200일선          3) 200일선이 1개월 전보다 높다
   4) 50일선 > 150일선, 200일선      5) 종가 > 50일선              6) 종가가 52주 저가보다 30% 이상 높다
   7) 종가가 52주 고가의 75% 이상    8) RS 백분위 70 이상 (가중 상대강도: 3개월 40% + 6·9·12개월 각 20%)

검증(validate): 매월 말 규칙을 통과한 종목을 다음 날 시가에 동일가중으로 샀을 때의 h거래일 수익률에서
같은 날 유니버스 평균을 뺀 초과수익률. msl/factors.py와 같은 체결·상장폐지 처리. alphalens 결과의 독립 재계산도 겸한다.
스캔(scan): 최신 거래일 기준 후보 종목 표.

실행: python -m msl.screen validate KR | python -m msl.screen scan KR
"""
import json
import os
import sys
import numpy as np
import pandas as pd
from . import config as C
from .factors import PERIODS, compute_factors, eligible, month_ends, panel
from .validate import nw_t

RULE_NAMES = {
    "tt7": "트렌드 템플릿 1~7번(가격·이평 조건)",
    "tt8": "트렌드 템플릿 8조건(RS 70 이상 포함)",
    "tt8_volbo": "트렌드 템플릿 8조건 + 최근 5일 내 거래량 동반 60일 신고가",
    "high52_tt7": "52주 고가 근접도 상위 20% + 트렌드 템플릿 1~7번",
    "high52_top": "52주 고가 근접도 상위 20%",
    "rs_top": "가중 상대강도 상위 20%",
}
# 다종목 검증(reports/overfit_*.json)에서 다중검정 보정 뒤에도 남은 규칙. 스캐너의 1차 선별 기준으로 쓴다.
CORE = {"KR": "high52_top", "US": "rs_top"}


def features(px, mkt):
    """스캐너·검증 공통 특징(날짜 x 종목)."""
    close, vol = px["close"], px["vol"]
    c = close.ffill(limit=5)
    el = eligible(px, mkt)
    f = compute_factors(close)
    ma = {n: c.rolling(n, min_periods=int(n * 0.8)).mean() for n in (50, 150, 200)}
    lo, hi = c.rolling(252, min_periods=200).min(), c.rolling(252, min_periods=200).max()
    cond = {
        1: (c > ma[150]) & (c > ma[200]),
        2: ma[150] > ma[200],
        3: ma[200] > ma[200].shift(21),
        4: (ma[50] > ma[150]) & (ma[50] > ma[200]),
        5: c > ma[50],
        6: c >= 1.30 * lo,
        7: c >= 0.75 * hi,
    }
    pct = lambda x: x.where(el).rank(axis=1, pct=True) * 100       # 유니버스(하한 통과 종목) 안의 백분위
    rs_pct, hi_pct = pct(f["rs_w"]), pct(f["high52"])
    cond[8] = rs_pct >= 70
    tt7 = cond[1] & cond[2] & cond[3] & cond[4] & cond[5] & cond[6] & cond[7]
    # 승률 진단(msl/trades.py hitmap)에서 나온 회피 특성: 고변동성, 과열 회전율, 최근 급락
    ret = close.pct_change(fill_method=None)
    vol_pct = pct(ret.rolling(60, min_periods=40).std())
    turn_pct = pct(px["tv"].rolling(20, min_periods=15).mean() / px["mcap"])
    crash20 = (ret <= -0.10).rolling(20, min_periods=1).sum() > 0
    vratio = vol / vol.rolling(20, min_periods=15).mean().shift(1)
    bo = (close > close.shift(1).rolling(60, min_periods=40).max()) & (vratio >= 1.5)
    bo5 = bo.astype(float).rolling(5, min_periods=1).max() > 0
    rules = {"tt7": tt7 & el, "tt8": tt7 & cond[8] & el, "tt8_volbo": tt7 & cond[8] & bo5 & el,
             "high52_tt7": (hi_pct >= 80) & tt7 & el, "high52_top": (hi_pct >= 80) & el, "rs_top": (rs_pct >= 80) & el}
    return dict(el=el, f=f, ma=ma, cond=cond, rs_pct=rs_pct, hi_pct=hi_pct, vratio=vratio, bo=bo, bo5=bo5,
                vol_pct=vol_pct, turn_pct=turn_pct, crash20=crash20,
                rules=rules, score=sum(v.astype(int) for v in cond.values()))


def validate(market, out_dir="reports"):
    mkt = C.KR if market == "KR" else C.US
    px = panel(market)
    ft = features(px, mkt)
    close = px["close"]
    entry = px["open"].shift(-1)
    entry = entry.where(entry.notna(), close.shift(-1)).ffill(limit=260)
    dates = month_ends(close.index, C.START)
    is_end = pd.Timestamp(C.IS_END)
    el = ft["el"].loc[dates]
    rows, series = [], {}
    for h in PERIODS:
        fwd = (entry.shift(-h) / entry - 1).loc[dates]
        ok = el & fwd.notna()
        base = fwd.where(ok).mean(axis=1)
        lag = max(int(np.ceil(h / 21)) - 1, 0)
        for name, R in ft["rules"].items():
            sel = R.loc[dates] & ok
            n = sel.sum(axis=1)
            ex = (fwd.where(sel).mean(axis=1) - base).where(n >= 5).dropna()
            series[(name, h)] = ex
            for per, sl in (("전체", slice(None)), ("표본 내 2015~2020", slice(None, is_end)), ("표본 외 2021~", slice(is_end, None))):
                x = ex.loc[sl]
                if len(x) < 12:
                    continue
                rows.append(dict(market=market, rule=name, period=per, h=h, months=len(x),
                                 avg_names=float(n.reindex(x.index).mean()), share=float((n / ok.sum(axis=1)).reindex(x.index).mean()),
                                 excess=float(x.mean()), t_nw=float(nw_t(x.values, lag)), hit=float((x > 0).mean())))
    res = pd.DataFrame(rows)
    res.to_csv(f"{out_dir}/screen_rules_{market}.csv", index=False)
    s = pd.DataFrame({f"{k[0]}|{k[1]}": v for k, v in series.items()})
    s.index.name = "date"
    s.to_csv(f"{out_dir}/screen_rule_series_{market}.csv")          # 과최적화 보정 입력
    return res


def scan(market, out_dir="reports/scan", years=None):
    """최신 거래일 기준 후보 표. 1차 선별은 검증을 통과한 규칙(CORE), 나머지 조건은 참고 열로 붙인다."""
    mkt = C.KR if market == "KR" else C.US
    px = panel(market, years)
    ft = features(px, mkt)
    close = px["close"]
    t = close.index[-1]
    last = lambda x: x.loc[t]
    core = ft["rules"][CORE[market]]
    el = last(ft["el"])
    df = pd.DataFrame({
        "name": px["names"].reindex(close.columns),
        "close": last(close), "mcap": last(px["mcap"]), "tv20": last(px["tv"].rolling(20, min_periods=15).mean()),
        "high52": last(ft["f"]["high52"]), "high52_pct": last(ft["hi_pct"]), "rs_pct": last(ft["rs_pct"]),
        "ret_3m": last(close.ffill(limit=5).pct_change(63, fill_method=None)),
        "ma200_dist": last(ft["f"]["ma200_dist"]),
        "tt_score": last(ft["score"]), "tt7": last(ft["rules"]["tt7"]), "tt8": last(ft["rules"]["tt8"]),
        "vratio": last(ft["vratio"]), "vol_breakout_5d": last(ft["bo5"]),
        "vol_pct": last(ft["vol_pct"]), "turn_pct": last(ft["turn_pct"]), "crash_20d": last(ft["crash20"]),
        "core": last(core), "core_days": 0,
    })
    # 1차 선별 규칙을 연속으로 통과한 거래일 수(1이면 오늘 새로 들어온 종목)
    cc = core.iloc[-260:].values.astype(int)
    df["core_days"] = np.cumprod(cc[::-1], axis=0).sum(axis=0)
    df["low_vol"] = df["vol_pct"] < 40                                         # 승률 필터: 변동성 하위 40%
    df["warn"] = (df["vol_pct"] >= 80) | (df["turn_pct"] >= 80) | df["crash_20d"].astype(bool)   # 회피 경보
    df = df[el & last(close).notna()]
    df.index.name = "code"
    order = ["low_vol", "high52"] if market == "KR" else ["tt8", "tt7", "tt_score", "rs_pct"]
    cand = df[df["core"]].sort_values(order, ascending=False)
    os.makedirs(out_dir, exist_ok=True)
    day = t.strftime("%Y%m%d")
    cand.drop(columns="core").to_csv(f"{out_dir}/{market}_{day}.csv")
    cand.drop(columns="core").to_csv(f"{out_dir}/latest_{market}.csv")
    meta = dict(market=market, date=str(t.date()), eligible=int(len(df)), core_rule=CORE[market],
                core_rule_name=RULE_NAMES[CORE[market]], candidates=int(len(cand)),
                new_today=int((cand["core_days"] == 1).sum()), new_5d=int((cand["core_days"] <= 5).sum()),
                tt8_pass=int(cand["tt8"].sum()), tt8_universe=int(df["tt8"].sum()),
                vol_breakout_5d=int(cand["vol_breakout_5d"].sum()),
                low_vol=int(cand["low_vol"].sum()), warn=int(cand["warn"].sum()),
                above_ma200_share=float((df["ma200_dist"] > 0).mean()))
    json.dump(meta, open(f"{out_dir}/latest_{market}.json", "w"), ensure_ascii=False, indent=1)
    return cand, meta


if __name__ == "__main__":
    cmd, mk = sys.argv[1], sys.argv[2]
    pd.set_option("display.width", 220)
    if cmd == "validate":
        r = validate(mk)
        for per in r.period.unique():
            print(per)
            print(r[r.period == per].pivot(index="rule", columns="h", values=["excess", "t_nw"]).round(3).to_string())
        print(r[(r.period == "전체") & (r.h == 120)][["rule", "avg_names", "share"]].round(2).to_string(index=False))
    else:
        yrs = [int(y) for y in sys.argv[3:]] or None
        cand, meta = scan(mk, years=yrs)
        print(json.dumps(meta, ensure_ascii=False))
        print(cand.head(25).round(3).to_string())
