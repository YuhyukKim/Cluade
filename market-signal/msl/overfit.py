"""다중검정·과최적화 보정 — ml4t-diagnostic 사용.

지금까지 시험한 모든 조합(이벤트형 매수 신호, 팩터 상위 20%, 스캐너 규칙 각각 x 보유기간)을 한 묶음으로 보고
'가장 좋아 보이는 조합이 우연으로도 나올 수준인가'를 네 가지로 확인한다.
  1) 기대 최대 t값: 효과가 전혀 없어도 K개를 시험하면 가장 좋은 것의 t값은 이 정도 나온다
  2) Deflated Sharpe Ratio(DSR): 시험 횟수를 감안했을 때 가장 좋은 조합의 참 성과가 0보다 클 확률
  3) White's Reality Check: 블록 부트스트랩으로 본 '하나라도 진짜가 있는가'의 p값
  4) PBO(조합 대칭 교차검증): 앞 구간에서 1등인 조합이 뒤 구간에서 중간 이하로 떨어질 확률
입력은 월별 코호트 평균 초과수익률(reports/cohorts_*.csv, reports/factor_top_quintile_*.csv)이다.
보유기간이 서로 달라 수익률을 '21거래일당'으로 환산하고, 표본 겹침은 Newey-West 표준오차로 반영한다.

실행: python -m msl.overfit KR   (또는 US)
"""
import itertools
import json
import sys
import numpy as np
import pandas as pd
from scipy import stats as ss
from ml4t.diagnostic.evaluation import stats as mst
from .validate import nw_t


def trial_matrix(market, rep="reports"):
    """월 x 조합 행렬(21거래일당 초과수익률)과 조합별 보유기간."""
    coh = pd.read_csv(f"{rep}/cohorts_{market}.csv")
    coh = coh[coh.signal.str.startswith("buy_")]
    ev = coh.pivot_table(index="month", columns=["signal", "h"], values="excess")
    ev.index = pd.PeriodIndex(ev.index, freq="M")
    top = pd.read_csv(f"{rep}/factor_top_quintile_{market}.csv", parse_dates=["date"]).set_index("date")
    top.index = top.index.to_period("M")
    top.columns = pd.MultiIndex.from_tuples([(f"top20_{c.split('|')[0]}", int(c.split("|")[1])) for c in top.columns])
    parts = [ev, top]
    try:                                        # 스캐너 규칙(msl/screen.py). 팩터 상위 20%와 같은 가설인 두 규칙은 중복이라 뺀다
        sr = pd.read_csv(f"{rep}/screen_rule_series_{market}.csv", parse_dates=["date"]).set_index("date")
        sr.index = sr.index.to_period("M")
        sr = sr[[c for c in sr.columns if c.split("|")[0] not in ("high52_top", "rs_top")]]
        sr.columns = pd.MultiIndex.from_tuples([(f"rule_{c.split('|')[0]}", int(c.split("|")[1])) for c in sr.columns])
        parts.append(sr)
    except FileNotFoundError:
        pass
    M = pd.concat(parts, axis=1).sort_index()
    hs = np.array([h for _, h in M.columns])
    last = M.index.max()
    # 공통 표본: 가장 긴 보유기간(250일)의 결과가 확정된 달까지
    end = top[[c for c in top.columns if c[1] == hs.max()]].dropna(how="all").index.max()
    M = M.loc[:end].fillna(0.0)                 # 신호가 없던 달 = 포지션 없음 = 초과수익 0
    M = M * (21.0 / hs)
    M.columns = [f"{s}|{h}" for s, h in M.columns]
    return M, hs, str(last)


def cscv_pbo(M, n_blocks=10):
    X = M.values
    T = (len(X) // n_blocks) * n_blocks
    blocks = np.array_split(np.arange(len(X) - T, len(X)), n_blocks)
    perf = lambda idx: X[idx].mean(0) / np.where(X[idx].std(0) > 0, X[idx].std(0), np.nan)
    IS, OOS = [], []
    for comb in itertools.combinations(range(n_blocks), n_blocks // 2):
        i = np.concatenate([blocks[b] for b in comb])
        o = np.concatenate([blocks[b] for b in range(n_blocks) if b not in comb])
        IS.append(perf(i)); OOS.append(perf(o))
    return mst.compute_pbo(np.nan_to_num(np.array(IS)), np.nan_to_num(np.array(OOS)))


def run(market, rep="reports"):
    M, hs, last = trial_matrix(market, rep)
    T, K = M.shape
    lag = np.maximum(np.ceil(hs / 21).astype(int) - 1, 0)
    t = np.array([nw_t(M.iloc[:, j].values, int(lag[j])) for j in range(K)])
    sr = t / np.sqrt(T)                                  # 겹침을 반영한 월 단위 샤프(HAC)
    order = np.argsort(-t)
    best = order[0]
    keff = mst.effective_number_of_trials(M.values, method="effective_rank")
    k_eff = float(getattr(keff, "effective_trials", getattr(keff, "k_eff", np.nan)))
    x = M.iloc[:, best].values
    out = dict(market=market, months=T, first=str(M.index[0]), last=str(M.index[-1]), trials=K, trials_effective=k_eff,
               best=M.columns[best], best_mean_per_21d=float(x.mean()), best_t=float(t[best]),
               n_t_above_2=int((t > 2).sum()), n_t_below_minus_2=int((t < -2).sum()))
    sk, ku = float(ss.skew(x)), float(ss.kurtosis(x))
    # DSR은 '효과가 없을 때 조합 간 샤프의 분산(V)'과 시험 횟수(K)를 어떻게 잡느냐에 따라 달라져 세 가지를 모두 낸다.
    #   null : V = 1/T (효과가 없을 때의 이론값), K = 시험 횟수 그대로
    #   eff  : V = 조합 간 실제 분산, K = 상관을 감안한 유효 시험 횟수
    #   raw  : V = 조합 간 실제 분산, K = 시험 횟수 그대로 (가장 엄격. 음(-)의 효과가 뚜렷한 조합이 많으면 V가 커져 과하게 보수적)
    v_emp = float(np.var(sr, ddof=1))
    for label, k, v in (("null", K, 1.0 / T), ("eff", max(k_eff, 1.0), v_emp), ("raw", K, v_emp)):
        d = mst.deflated_sharpe_ratio_from_statistics(
            observed_sharpe=float(sr[best]), n_samples=T, n_trials=int(round(k)), variance_trials=v,
            skewness=sk, excess_kurtosis=ku, autocorrelation=0.0, frequency="monthly")
        out[f"expected_max_t_{label}"] = float(mst.compute_expected_max_sharpe(k, v) * np.sqrt(T))
        out[f"dsr_{label}"] = float(d.probability)
    # Reality Check: 변동성이 큰 조합이 귀무분포를 지배하지 않도록 조합별 표준편차로 나눈 뒤(표준화) 검정한다
    Z = M.values / M.values.std(0, ddof=1)
    rc = mst.whites_reality_check(np.zeros(T), Z, bootstrap_samples=5000, block_size=12, random_state=0)
    out["reality_check_p"] = float(rc["p_value"])
    p_one = 1 - ss.norm.cdf(t)
    bh = mst.benjamini_hochberg_fdr(list(p_one), alpha=0.05, return_details=True)
    out["fdr5_discoveries"] = [M.columns[j] for j in np.where(bh["rejected"])[0]]
    pbo = cscv_pbo(M)
    out.update(pbo=float(pbo.pbo), pbo_combinations=int(pbo.n_combinations),
               pbo_is_best_oos_rank_median=float(pbo.is_best_rank_oos_median))
    tab = pd.DataFrame(dict(trial=M.columns, h=hs, mean_per_21d=M.mean().values, t_nw=t,
                            fdr_adj_p=bh["adjusted_p_values"])).sort_values("t_nw", ascending=False)
    tab.to_csv(f"{rep}/overfit_trials_{market}.csv", index=False)
    json.dump(out, open(f"{rep}/overfit_{market}.json", "w"), ensure_ascii=False, indent=1)
    return out, tab


if __name__ == "__main__":
    mk = sys.argv[1] if len(sys.argv) > 1 else "KR"
    out, tab = run(mk)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    print(tab.head(10).round(4).to_string(index=False))
    print(tab.tail(5).round(4).to_string(index=False))
