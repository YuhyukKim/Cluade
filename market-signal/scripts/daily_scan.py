"""일일 스캔: 자료 갱신 -> 국면 판정 -> 한국·미국 후보 표 -> reports/scan/latest.md
GitHub Actions(.github/workflows/market-signal.yml)에서 매일 실행한다. 로그인·API 키가 필요 없다.
  한국: FinanceData/marcap(최근 3개 연도 파일)   미국·거시: Yahoo Finance
실행: python scripts/daily_scan.py [--no-fetch]
"""
import datetime as dt
import json
import os
import subprocess
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
import pandas as pd
from msl import screen

OUT = "reports/scan"
FETCH = "--no-fetch" not in sys.argv
today = dt.date.today()
notes = []


def sh(*a):
    print("$", *a, flush=True)
    subprocess.run([sys.executable, *a], check=True)


def step(label, fn):
    try:
        return fn()
    except Exception as e:
        traceback.print_exc()
        notes.append(f"{label} 실패: {str(e)[:120]}")
        return None


def warn(r):
    w = [nm for nm, on in (("고변동성", r["vol_pct"] >= 80), ("과열 회전율", r["turn_pct"] >= 80), ("최근 급락", bool(r["crash_20d"]))) if on]
    return ", ".join(w)


def table(cand, market, n=30):
    unit, div = ("억 원", 1e8) if market == "KR" else ("억 달러", 1e8)
    head = f"| 종목 | 종가 | 시가총액({unit}) | 52주 고가 대비 | RS 백분위 | 변동성 백분위 | 경보 | 템플릿 | 연속 통과일 |"
    rows = [head, "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for code, r in cand.head(n).iterrows():
        nm = str(r["name"]).replace(" Common Stock", "").replace(" Class A", "")[:28]
        rows.append(f"| {nm} ({code}) | {r['close']:,.{0 if market == 'KR' else 2}f} | {r['mcap'] / div:,.0f} | {r['high52'] * 100:.0f}% | "
                    f"{r['rs_pct']:.0f} | {r['vol_pct']:.0f} | {warn(r)} | {int(r['tt_score'])}/8 | {int(r['core_days'])} |")
    return "\n".join(rows)


md = [f"# 일일 스캔 ({today})", "",
      "주문은 내지 않는다. 아래 표는 검증을 통과한 1차 선별 규칙에 해당하는 종목이며 투자 권유가 아니다.", ""]

# ---- 국면
if FETCH:
    step("거시 가격 수집", lambda: sh("scripts/fetch_macro.py"))
reg = step("국면 판정", lambda: __import__("msl.regime", fromlist=["nowcast"]).nowcast(OUT))
if reg:
    lab = {"risk_KR": "한국 위험 국면(KOSPI)", "risk_US": "미국 위험 국면(S&P 500)", "growth": "성장 대용치", "infl": "물가 대용치", "regime4": "성장 x 물가"}
    md += ["## 국면", "", "| 구분 | 판정 | 기준일 | 올해 들어 지속 거래일 |", "| --- | --- | --- | --- |"]
    md += [f"| {lab[k]} | {v['state']} | {v['date']} | {v['days_in_state']} |" for k, v in reg["latest"].items()]
    md += ["", "통계적 점프 모형(jumpmodels)의 온라인 추론 결과다. 약세 판정은 '변동성이 큰 구간'을 뜻하며 수익률 예측력은 검증에서 확인되지 않았다.", ""]

# ---- 한국
y = today.year
if FETCH:
    step("한국 자료 수집", lambda: sh("scripts/fetch_marcap.py", str(y - 2)))
kr = step("한국 스캔", lambda: screen.scan("KR", OUT, years=[y - 2, y - 1, y]))
# ---- 미국
if FETCH:
    start = (today - dt.timedelta(days=830)).isoformat()
    step("미국 자료 수집", lambda: sh("scripts/fetch_us.py", "2e9", start))
us = step("미국 스캔", lambda: screen.scan("US", OUT))

for label, res, mk in (("한국 (코스피·코스닥)", kr, "KR"), ("미국", us, "US")):
    if not res:
        continue
    cand, m = res
    md += [f"## {label} — 기준일 {m['date']}", "",
           f"- 1차 선별 규칙: **{m['core_rule_name']}**",
           f"- 유니버스 {m['eligible']:,}종목 중 후보 {m['candidates']}종목 (오늘 새로 들어온 종목 {m['new_today']}, 최근 5일 {m['new_5d']})",
           f"- 후보 중 트렌드 템플릿 8조건 통과 {m['tt8_pass']}종목, 최근 5일 내 거래량 동반 60일 신고가 {m['vol_breakout_5d']}종목",
           f"- 후보 중 변동성 하위 40%(승률 필터 통과) {m['low_vol']}종목, 회피 경보(고변동성·과열 회전율·최근 급락) {m['warn']}종목",
           f"- 유니버스에서 200일선 위에 있는 종목 비중 {m['above_ma200_share'] * 100:.0f}%", "",
           table(cand, mk), "",
           f"전체 후보는 `latest_{mk}.csv`. 정렬은 {'변동성 하위 40% 여부, 52주 고가 근접도' if mk == 'KR' else '템플릿 통과 여부, 템플릿 점수, RS 백분위'} 순이다.", ""]
if notes:
    md += ["## 실행 중 문제", ""] + [f"- {n}" for n in notes] + [""]
os.makedirs(OUT, exist_ok=True)
open(f"{OUT}/latest.md", "w").write("\n".join(md))
print("\n".join(md)[:3000])
if not kr and not us:
    raise SystemExit("한국·미국 스캔이 모두 실패했다")
