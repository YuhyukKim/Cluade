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
        "- 한국: 네이버 수정주가(FinanceDataReader). 상장폐지 보통주 포함. 거래량은 분할 조정이 불완전하다. 시가총액은 '수정종가 × 현재 상장주식수' 근사다.",
        "- 미국: 현재 상장된 시가총액 20억 달러 이상 종목만 포함해 생존편향이 있다. 기준선과 신호 수익률이 모두 높게 잡힌다.",
        "- 배당은 반영하지 않았다.", ""]
open("reports/validation_summary.md", "w").write("\n".join(out))
print("\n".join(out)[:6000])
