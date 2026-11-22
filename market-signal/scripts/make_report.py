"""reports/validation_{KR,US}.csv -> reports/validation_summary.md"""
import json
import pandas as pd

NAMES = {
    "buy_bo60_v1": "60일 신고가 돌파 (V1)",
    "buy_bo60_v2": "60일 신고가 돌파 + 거래량·캔들·매물대 확인 (V2)",
    "buy_bo250": "52주 신고가 돌파 첫날",
    "buy_bo250_vol": "52주 신고가 돌파 + 거래량·캔들 확인",
    "buy_pb_v1": "상승 추세 눌림목 (V1)",
    "buy_pb_v2": "상승 추세 눌림목 + 지지·OBV 확인 (V2)",
    "buy_gc_20_60": "이평 골든크로스 20/60",
    "buy_rsi30": "RSI 30 상향 돌파",
    "buy_surge_book": "교재 1단계 급등일 (거래대금 1,000억·+12%·1년 신고가)",
    "sell_ma60_macd": "매도: 60일선 이탈 + MACD 약세",
    "sell_below_ma120": "매도: 120일선 하향 이탈",
    "sell_dc_20_60": "매도: 이평 데드크로스 20/60",
}
HS = (20, 60, 120, 250)


def table(res, period):
    x = res[res.period == period]
    lines = ["| 신호 | 건수 | " + " | ".join(f"{h}일" for h in HS) + " |", "| --- | --- | " + " | ".join("---" for _ in HS) + " |"]
    for k, nm in NAMES.items():
        g = x[x.signal == k].set_index("h")
        if g.empty:
            continue
        cells = []
        for h in HS:
            if h in g.index:
                r = g.loc[h]
                cells.append(f"{r.cohort_excess * 100:+.1f}% ({r.t_nw:+.1f})")
            else:
                cells.append("")
        n = int(g["n"].max())
        lines.append(f"| {nm} | {n:,} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


out = ["# 다종목 신호 검증 결과", "",
       "신호 다음 날 시가에 사서 h거래일 뒤 종가까지의 수익률에서, 같은 날 유니버스(하한 통과 종목) 평균 수익률을 뺀 초과수익률이다.",
       "표의 값은 신호 발생 월별 평균 초과수익률의 평균이고, 괄호 안은 Newey-West t값이다(|t| > 2 정도면 통계적으로 의미 있음).",
       "같은 종목·같은 신호는 10거래일 안에서 첫 번째만 셌다. 거래비용은 빼지 않았다(왕복 약 0.33%).", ""]
for mk, label in (("KR", "한국 (코스피·코스닥)"), ("US", "미국")):
    try:
        res = pd.read_csv(f"reports/validation_{mk}.csv")
        meta = json.load(open(f"reports/validation_{mk}_meta.json"))
    except FileNotFoundError:
        continue
    out += [f"## {label}", "",
            f"- 기간: {meta['calendar'][0]} ~ {meta['calendar'][1]} (신호는 2015년부터)",
            f"- 하한을 한 번이라도 통과한 종목 {meta['stocks_with_eligible_days']:,}개, 하루 평균 {meta['avg_eligible_per_day']:.0f}개, 종목-일 {meta['eligible_stock_days']:,}건", ""]
    b = res[(res.signal.str.startswith("기준")) & (res.period == "전체")].set_index("h")
    out += ["기준선(하한 통과 종목을 임의의 날에 샀을 때 평균 수익률): " +
            ", ".join(f"{h}일 {b.loc[h].raw * 100:+.1f}%" for h in HS), ""]
    for per in ("전체", "표본 내 2015~2020", "표본 외 2021~"):
        out += [f"### {per}", "", table(res, per), ""]
    if "ladder" in meta:
        out += ["### 교재 1단계 분할매수 규칙 모의", "",
                "급등일 다음 날 종가에 1차 매수, 급등일 저가까지 5분할 지정가, 평단 +4% 청산, 급등일 저가 −4% 손절, 20거래일 경과 시 청산. 왕복 비용 0.33% 반영.", "",
                "| 구간 | 거래 수 | 승률 | 평균 이익 | 평균 손실 | 투입금 대비 평균 | 배정예산 대비 평균 | 평균 보유일 |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for per, g in meta["ladder"].items():
            out.append(f"| {per} | {g['n']:,} | {g['win'] * 100:.0f}% | {g['avg_win'] * 100:+.1f}% | {g['avg_loss'] * 100:+.1f}% | "
                       f"{g['avg_ret_invested'] * 100:+.2f}% | {g['avg_ret_budget'] * 100:+.2f}% | {g['avg_days']:.1f} |")
        out.append("")
out += ["## 데이터 한계", "",
        "- 한국: FinanceData/marcap(KRX 원자료)에서 복원한 수정주가·수정거래량, 그날의 거래대금·시가총액. 거래가 끝난(상장폐지 등) 종목 포함. 현금배당은 반영하지 않았다.",
        "- 미국: 현재 상장된 시가총액 20억 달러 이상 종목만 포함해 생존편향이 있다. 기준선과 신호 수익률이 모두 높게 잡힌다. 시가총액은 '종가 × 현재 주식수' 근사다.",
        "- 연속형 팩터, 스캐너 규칙, 다중검정 보정, 국면 판정 결과는 `research_summary.md`에 있다.", ""]
open("reports/validation_summary.md", "w").write("\n".join(out))
print("validation_summary.md", len(out), "줄")

# ====================================================================== research_summary.md
import os
import sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from msl.factors import FACTOR_NAMES
from msl.screen import CORE, RULE_NAMES
from msl.validate import nw_t

pc = lambda v, d=1: f"{v * 100:+.{d}f}%"
cell = lambda v, t: f"{pc(v)} ({t:+.1f})"
R = ["# 연속형 팩터·스캐너 규칙·과최적화 보정·국면 판정 결과", "",
     "괄호 안은 Newey-West t값이다. 수익률은 '다음 거래일 시가 → h거래일 뒤 시가', 같은 날 유니버스 평균을 뺀 초과수익률이다. 거래비용은 빼지 않았다.", ""]

# ---- 1. 데이터
try:
    ck = json.load(open("reports/marcap_check.json"))
    um = json.load(open("reports/validation_KR_meta.json"))
    R += ["## 1. 한국 데이터: marcap 연결", "",
          f"- 종목 {um['stocks_in_universe_file']:,}개(보통주, 스팩 제외, 거래가 끝난 종목 포함), 기간 {um['calendar'][0]} ~ {um['calendar'][1]}",
          "- marcap은 수정주가가 아니어서, KRX의 '대비'에서 기준가(종가 − 대비)를 구해 분할·증자·감자·권리락을 종목별로 복원했다(`msl/marcap.py`).",
          f"- 네이버 수정주가와 대조({ck['stocks']:,}종목, {ck['naver_days']:,}종목-일): 거래일 누락 {ck['missing_in_marcap']:,}건({ck['missing_share'] * 100:.3f}%), "
          f"권리 이벤트일 수익률 일치 {ck['events_agree']:,}/{ck['events']:,}건({ck['events_agree_share'] * 100:.1f}%)",
          f"- 일간 수익률이 0.5%p 넘게 다른 종목-일은 {ck['ret_mismatch_share'] * 100:.1f}%다. 이벤트가 없는 날에는 복원값의 수익률이 KRX 원주가 수익률과 같으므로, 이 차이는 네이버 수정주가의 반올림에서 생긴 것으로 본다.", ""]
except FileNotFoundError:
    pass

# ---- 2. 팩터
R += ["## 2. 연속형 팩터 (alphalens-reloaded)", "",
      "매월 말 유니버스 안에서 팩터 값으로 5분위를 나눴다. '상위 20%'는 5분위의 초과수익률, 'IC'는 팩터 순위와 이후 수익률 순위의 상관이다.", ""]
for mk, label in (("KR", "한국"), ("US", "미국")):
    f = pd.read_csv(f"reports/factors_{mk}.csv")
    m = json.load(open(f"reports/factors_{mk}_meta.json"))
    R += [f"### {label} — {m['first']} ~ {m['last']}, 월 {m['months']}회, 평균 {m['avg_eligible']:.0f}종목", "",
          "| 팩터 | IC 120일 | 상위 20% 20일 | 60일 | 120일 | 250일 | 120일 표본 내 | 120일 표본 외 |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for k, nm in FACTOR_NAMES.items():
        g = f[(f.factor == k) & (f.period == "전체")].set_index("h")
        gi = f[(f.factor == k) & (f.h == 120)].set_index("period")
        R.append(f"| {nm} | {g.loc[120].ic_mean:+.3f} ({g.loc[120].ic_t:+.1f}) | " + " | ".join(cell(g.loc[h].top_excess, g.loc[h].top_t) for h in (20, 60, 120, 250))
                 + f" | {cell(gi.loc['표본 내 2015~2020'].top_excess, gi.loc['표본 내 2015~2020'].top_t)} | {cell(gi.loc['표본 외 2021~'].top_excess, gi.loc['표본 외 2021~'].top_t)} |")
    R.append("")

# ---- 3. 스캐너 규칙
R += ["## 3. 스캐너 규칙 (트렌드 템플릿 + 상대강도 + 거래량 돌파)", "",
      "매월 말 규칙을 통과한 종목을 동일가중으로 샀을 때의 초과수익률이다(`msl/screen.py`, alphalens와 별도로 계산).", ""]
for mk, label in (("KR", "한국"), ("US", "미국")):
    r = pd.read_csv(f"reports/screen_rules_{mk}.csv")
    R += [f"### {label}", "", "| 규칙 | 평균 종목 수 | 20일 | 60일 | 120일 | 250일 | 120일 표본 내 | 120일 표본 외 |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for k, nm in RULE_NAMES.items():
        g = r[(r.rule == k) & (r.period == "전체")].set_index("h")
        gi = r[(r.rule == k) & (r.h == 120)].set_index("period")
        if g.empty:
            continue
        star = " **(스캐너 1차 선별)**" if CORE[mk] == k else ""
        R.append(f"| {nm}{star} | {g.loc[120].avg_names:.0f} | " + " | ".join(cell(g.loc[h].excess, g.loc[h].t_nw) for h in (20, 60, 120, 250))
                 + f" | {cell(gi.loc['표본 내 2015~2020'].excess, gi.loc['표본 내 2015~2020'].t_nw)} | {cell(gi.loc['표본 외 2021~'].excess, gi.loc['표본 외 2021~'].t_nw)} |")
    R.append("")

# ---- 4. 과최적화 보정
R += ["## 4. 다중검정·과최적화 보정 (ml4t-diagnostic)", "",
      "이벤트형 매수 신호, 팩터 상위 20%, 스캐너 규칙을 보유기간별로 모두 한 묶음으로 넣었다. 수익률은 21거래일당으로 환산했다.", "",
      "| 항목 | 한국 | 미국 | 읽는 법 |", "| --- | --- | --- | --- |"]
o = {mk: json.load(open(f"reports/overfit_{mk}.json")) for mk in ("KR", "US")}
k, u = o["KR"], o["US"]
R += [f"| 시험한 조합 수 (상관 감안 유효 수) | {k['trials']} ({k['trials_effective']:.0f}) | {u['trials']} ({u['trials_effective']:.0f}) | |",
      f"| 공통 표본 | {k['first']} ~ {k['last']} ({k['months']}개월) | {u['first']} ~ {u['last']} ({u['months']}개월) | 250일 수익률이 확정된 달까지 |",
      f"| 가장 좋은 조합 | {k['best']} | {u['best']} | 이름 뒤 숫자는 보유 거래일 |",
      f"| 그 조합의 t값 | {k['best_t']:.2f} | {u['best_t']:.2f} | |",
      f"| 효과가 없어도 기대되는 최대 t값 | {k['expected_max_t_null']:.2f} | {u['expected_max_t_null']:.2f} | 조합 수만큼 시험하면 우연으로 나오는 수준 |",
      f"| t > 2 / t < −2 인 조합 수 | {k['n_t_above_2']} / {k['n_t_below_minus_2']} | {u['n_t_above_2']} / {u['n_t_below_minus_2']} | |",
      f"| White's Reality Check p값 | {k['reality_check_p']:.3f} | {u['reality_check_p']:.3f} | 0.05 미만이면 '하나도 진짜가 없다'를 기각 |",
      f"| FDR 5% 통과 조합 | {', '.join(k['fdr5_discoveries']) or '없음'} | {', '.join(u['fdr5_discoveries']) or '없음'} | Benjamini-Hochberg |",
      f"| Deflated Sharpe (유효 조합 수 기준) | {k['dsr_eff']:.2f} | {u['dsr_eff']:.2f} | 0.95 이상이면 통과로 본다 |",
      f"| Deflated Sharpe (귀무 분산 / 조합 수 그대로) | {k['dsr_null']:.2f} / {k['dsr_raw']:.2f} | {u['dsr_null']:.2f} / {u['dsr_raw']:.2f} | 가정에 따른 범위 |",
      f"| PBO | {k['pbo'] * 100:.1f}% | {u['pbo'] * 100:.1f}% | 앞 구간 1등이 뒤 구간에서 중간 이하로 떨어질 확률 |", ""]

# ---- 5. 국면
try:
    rg = json.load(open("reports/regime.json"))
    perf = pd.read_csv("reports/regime_risk_performance.csv")
    st = pd.read_csv("reports/regime_states.csv", parse_dates=["date"]).set_index("date")
    R += ["## 5. 국면 판정 (jumpmodels)", "",
          "매년 초 그때까지의 자료로 다시 맞추고 그 해는 온라인 추론으로 판정했다(워크포워드). 전환 1회당 비용 0.1%, 판정 다음 날 종가에 포지션을 바꾼 것으로 계산했다.", "",
          "### 위험 국면을 매매 시점으로 썼을 때 (강세일 때만 보유)", "",
          "| 시장 | 방식 | 연수익률 | 변동성 | 샤프 | 최대낙폭 | 연간 전환 횟수 | 보유 비중 |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in perf.itertuples():
        R.append(f"| {'한국' if r.market == 'KR' else '미국'} | {r.model} | {pc(r.cagr)} | {r.vol * 100:.1f}% | {r.sharpe:.2f} | {pc(r.mdd)} | {r.switches_per_year:.1f} | {r.exposure * 100:.0f}% |")
    R += ["", "### 판정 뒤 지수 수익률 (연율)", "", "| 시장 | 약세 판정 비중 | 평균 지속 거래일 | 강세 판정 뒤 수익률 / 변동성 | 약세 판정 뒤 수익률 / 변동성 |", "| --- | --- | --- | --- | --- |"]
    for mk in ("KR", "US"):
        x = rg[f"risk_{mk}"]
        R.append(f"| {'한국' if mk == 'KR' else '미국'} ({x['oos'][0]}~) | {x['bear_share'] * 100:.0f}% | {x['avg_spell_days']:.0f} | {pc(x['ann_ret_bull'])} / {x['ann_vol_bull'] * 100:.0f}% | {pc(x['ann_ret_bear'])} / {x['ann_vol_bear'] * 100:.0f}% |")
    g, i, r4 = rg["growth"], rg["infl"], rg["regime4"]
    R += ["", "### 성장 × 물가 4국면 (시장가격 대용치)", "",
          f"- 연간 전환 횟수: 성장 {g['switches_per_year_jump']:.1f}회, 물가 {i['switches_per_year_jump']:.1f}회 (전환 벌점 없는 군집 {g['switches_per_year_lambda0']:.1f}회·{i['switches_per_year_lambda0']:.1f}회, 6개월 모멘텀 부호 규칙 {g['switches_per_year_sign_rule']:.1f}회·{i['switches_per_year_sign_rule']:.1f}회)",
          f"- 4국면 전체: 연 {r4['switches_per_year']:.1f}회 전환, 평균 {r4['avg_spell_days']:.0f}거래일 지속", ""]
    a4 = pd.read_csv("reports/regime4_asset_returns.csv")
    cols = [c for c in a4.columns if c not in ("regime", "share", "spells")]
    R += ["| 국면 | 비중 | " + " | ".join(cols) + " |", "| --- | --- | " + " | ".join("---" for _ in cols) + " |"]
    R += [f"| {r.regime} | {r.share * 100:.0f}% | " + " | ".join(pc(getattr(r, '_' + str(j + 4)) if not hasattr(r, c) else getattr(r, c), 0) for j, c in enumerate(cols)) + " |" for r in a4.itertuples()]
    R += ["", "판정 뒤 자산 수익률(연율)이다. 국면별 차이가 이론과 맞지 않아 이 분류는 아직 쓸 수 없다. 실제 거시지표(FRED·ECOS)가 필요하다.", "",
          "### 위험 국면별 신호 성과 (120일 초과수익률)", ""]
    for mk, label in (("KR", "한국"), ("US", "미국")):
        lk = pd.read_csv(f"reports/regime_signal_link_{mk}.csv")
        R += [f"**{label}**", "", "| 신호 | 강세 국면 (건수) | 약세 국면 (건수) | 60일: 강세 / 약세 |", "| --- | --- | --- | --- |"]
        for sg in lk.signal.unique():
            b, w = lk[(lk.signal == sg) & (lk.regime == "강세")], lk[(lk.signal == sg) & (lk.regime == "약세")]
            if b.empty or w.empty:
                continue
            b, w = b.iloc[0], w.iloc[0]
            R.append(f"| {NAMES.get(sg, sg)} | {cell(b.ex120, b.ex120_t)} ({b.n:,}) | {cell(w.ex120, w.ex120_t)} ({w.n:,}) | {cell(b.ex60, b.ex60_t)} / {cell(w.ex60, w.ex60_t)} |")
        # 스캐너 1차 선별 규칙의 국면별 성과
        sr = pd.read_csv(f"reports/screen_rule_series_{mk}.csv", parse_dates=["date"]).set_index("date")
        s = st[f"risk_{mk}"].dropna().reindex(sr.index, method="ffill")
        parts = []
        for h in (60, 120):
            x = sr[f"{CORE[mk]}|{h}"]
            for v, nm in ((0, "강세"), (1, "약세")):
                y = x[s == v].dropna()
                parts.append(f"{h}일 {nm} {cell(y.mean(), nw_t(y.values, int(np.ceil(h / 21)) - 1))} ({len(y)}개월)")
        R += ["", f"스캐너 1차 선별 규칙({RULE_NAMES[CORE[mk]]})의 국면별 초과수익률: " + ", ".join(parts), ""]
    R += ["### 현재 판정", "", "| 구분 | 판정 | 기준일 | 지속 거래일 |", "| --- | --- | --- | --- |"]
    lab = {"risk_KR": "한국 위험 국면", "risk_US": "미국 위험 국면", "growth": "성장 대용치", "infl": "물가 대용치", "regime4": "성장 × 물가"}
    R += [f"| {lab[kk]} | {v['state']} | {v['date']} | {v['days_in_state']} |" for kk, v in rg["latest"].items()] + [""]
except FileNotFoundError as e:
    print("국면 결과 없음", e)
# ---- 6. 매수·매도 규칙의 거래 단위 검증과 승률 진단
try:
    from msl.trades import ENTRY, EXIT
    R += ["## 6. 매수·매도 규칙의 승률 (msl/trades.py)", "",
          "승률은 비용 차감 수익률이 0보다 큰 거래의 비중이다. 기저율은 매월 말 유니버스 종목을 사서 120거래일 보유한 경우다. 초과수익은 진입일 유니버스 종목을 같은 기간 보유한 평균 대비다.", ""]
    for mk, label in (("KR", "한국"), ("US", "미국(생존편향으로 승률이 높게 잡힘)")):
        t = pd.read_csv(f"reports/trades_{mk}.csv")
        t = t[t.period == "전체"]
        R += [f"### {label}", "", "| 매수 | 매도 | 거래 수 | 승률 | 평균 수익 | 초과수익 | 평균 이익 / 평균 손실 | 평균 보유일 |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for r in t.itertuples():
            if r.entry not in ("기저율", "E0", "E4"):
                continue
            R.append(f"| {ENTRY.get(r.entry, '무작위(기저율)')} | {EXIT[r.exit]} | {r.n:,} | {r.hit_abs * 100:.1f}% | {pc(r.mean_net)} | {cell(r.mean_excess, r.t_excess) if r.entry != "기저율" else "—"} | {pc(r.avg_win, 0)} / {pc(r.avg_loss, 0)} | {r.avg_hold:.0f} |")
        h = pd.read_csv(f"reports/hitmap_{mk}.csv")
        R += ["", "특성별 120거래일 승률(매월 말 유니버스 기준). 승률 차이는 기저율 대비이며 괄호 안은 t값이다.", "",
              "| 특성 | 평균 종목 수 | 승률 | 승률 차이 | 초과수익 | 표본 내 승률 차이 | 표본 외 승률 차이 |", "| --- | --- | --- | --- | --- | --- | --- |"]
        g = h[h.h == 120].set_index(["period", "bucket"])
        for bk in h.bucket.unique():
            a_ = g.loc[("전체", bk)]
            if bk != "전체(기저율)" and abs(a_.hit_edge_t) < 2.5:
                continue
            io = [f"{g.loc[(p, bk)].hit_edge * 100:+.1f}%p ({g.loc[(p, bk)].hit_edge_t:+.1f})" if bk != "전체(기저율)" else "" for p in ("표본 내", "표본 외")]
            edge = f"{a_.hit_edge * 100:+.1f}%p ({a_.hit_edge_t:+.1f})" if bk != "전체(기저율)" else ""
            R.append(f"| {bk} | {a_.avg_n:.0f} | {a_.hit_abs * 100:.1f}% | {edge} | {cell(a_.excess, a_.excess_t) if bk != '전체(기저율)' else ''} | {io[0]} | {io[1]} |")
        R.append("")
except FileNotFoundError as e:
    print("거래 검증 결과 없음", e)
open("reports/research_summary.md", "w").write("\n".join(R))
print("research_summary.md", len(R), "줄")
