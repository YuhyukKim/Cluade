"""외국인 수급이 한국 시장에 미치는 영향: 시장 수준 분석.

자료: 한국투자증권 KIS Open API '시장별 투자자매매동향(일별)'(국내주식-075), data/kis/market_{KSP,KSQ}_investor_daily.csv
      순매수 금액 단위는 백만 원. 2000년 중반 이전은 값이 0이라 쓰지 않는다.
      시가총액은 FinanceData/marcap의 시장별 합계(2013~). 환율은 Yahoo Finance KRW=X.
정규화: 순매수 금액 ÷ 전일 시가총액 (bp). 지수 수익률은 KIS 자료의 지수 종가 기준.
t값은 Newey-West. 예측 회귀는 겹치는 구간을 감안해 지연 차수를 h-1로 둔다.

실행: python -m msl.flows   -> reports/flows_market.json, reports/flows_*.csv
"""
import json
import numpy as np
import pandas as pd

INV = {"frgn": "외국인", "orgn": "기관", "prsn": "개인", "etc_corp": "기타법인"}
START = "2013-01-02"


def load(mk):
    d = pd.read_csv(f"data/kis/market_{mk}_investor_daily.csv", encoding="utf-8-sig", parse_dates=["stck_bsop_date"]).set_index("stck_bsop_date").sort_index()
    out = pd.DataFrame({"idx": d["bstp_nmix_prpr"].astype(float)})
    for k in INV:
        out[k] = d[f"{k}_ntby_tr_pbmn"].astype(float) * 1e6          # 원
    out["frgn_reg"] = d["frgn_reg_ntby_pbmn"].astype(float) * 1e6
    out["ret"] = out["idx"].pct_change()
    return out[out.index >= "2000-07-01"]


def mcap(mk):
    import glob
    name = {"KSP": "KOSPI", "KSQ": "KOSDAQ"}[mk]
    parts = []
    for f in sorted(glob.glob("data/marcap/marcap-*.parquet")):
        x = pd.read_parquet(f, columns=["Date", "Market", "Marcap"])
        parts.append(x[x.Market == name].groupby("Date")["Marcap"].sum())
    return pd.concat(parts).sort_index()


def ols(y, X, lag=0):
    """절편 포함 OLS + Newey-West 표준오차. X는 DataFrame."""
    d = pd.concat([y, X], axis=1).dropna()
    yv, Xv = d.iloc[:, 0].values, np.column_stack([np.ones(len(d)), d.iloc[:, 1:].values])
    b = np.linalg.lstsq(Xv, yv, rcond=None)[0]
    e = yv - Xv @ b
    n, k = Xv.shape
    xe = Xv * e[:, None]
    S = xe.T @ xe
    for L in range(1, lag + 1):
        w = 1 - L / (lag + 1)
        G = xe[L:].T @ xe[:-L]
        S += w * (G + G.T)
    XtXi = np.linalg.inv(Xv.T @ Xv)
    V = XtXi @ S @ XtXi * n / (n - k)
    r2 = 1 - (e @ e) / ((yv - yv.mean()) @ (yv - yv.mean()))
    return dict(n=int(n), r2=float(r2), b={c: float(v) for c, v in zip(d.columns[1:], b[1:])},
                t={c: float(v / s) for c, v, s in zip(d.columns[1:], b[1:], np.sqrt(np.diag(V))[1:])}, a=float(b[0]))


def build(mk):
    d = load(mk)
    m = mcap(mk).reindex(d.index).ffill()
    for k in list(INV) + ["frgn_reg"]:
        d[k + "_bp"] = d[k] / m.shift(1) * 1e4
    d["mcap"] = m
    px = pd.read_parquet("data/macro_px.parquet")["KRW=X"].dropna()
    d["fx"] = px.reindex(d.index, method="ffill")
    d["fx_ret"] = d["fx"].pct_change()
    return d


def analyse(mk):
    full = build(mk)
    d = full[full.index >= START].copy()
    R = dict(market=mk, first=str(d.index[0].date()), last=str(d.index[-1].date()), days=len(d))
    # 1) 연도별 순매수(조 원)와 지수 수익률
    yr = (full[list(INV)].groupby(full.index.year).sum() / 1e12).round(1)
    yr["index_ret"] = full["idx"].groupby(full.index.year).last().pct_change().round(3)
    yr.to_csv(f"reports/flows_yearly_{mk}.csv")
    R["yearly"] = {int(y): {**{INV[k]: float(r[k]) for k in INV}, "지수수익률": None if pd.isna(r["index_ret"]) else float(r["index_ret"])} for y, r in yr.loc[2010:].iterrows()}
    R["buy_day_share"] = float((d["frgn"] > 0).mean())
    R["flow_sd_bp"] = float(d["frgn_bp"].std())
    R["avg_abs_flow_trn"] = float(d["frgn"].abs().mean() / 1e12)
    # 2) 동시적 관계
    cc = {}
    for freq, w in (("일", 1), ("주(5일)", 5), ("월(21일)", 21)):
        r = d["ret"].rolling(w).sum().iloc[::w] if w > 1 else d["ret"]
        row = {}
        for k in INV:
            f = d[k + "_bp"].rolling(w).sum().iloc[::w] if w > 1 else d[k + "_bp"]
            row[INV[k]] = float(r.corr(f))
        cc[freq] = row
    R["contemp_corr"] = cc
    o = ols(d["ret"] * 100, d[["frgn_bp"]], lag=5)
    R["contemp_ols"] = dict(slope_pct_per_bp=o["b"]["frgn_bp"], t=o["t"]["frgn_bp"], r2=o["r2"],
                            pct_per_trn_now=o["b"]["frgn_bp"] * 1e12 / d["mcap"].iloc[-1] * 1e4)
    o3 = ols(d["ret"] * 100, d[["frgn_bp", "orgn_bp"]], lag=5)
    R["contemp_ols_2"] = dict(b=o3["b"], t=o3["t"], r2=o3["r2"])
    up = ols(d["ret"] * 100, pd.DataFrame({"buy": d["frgn_bp"].clip(lower=0), "sell": d["frgn_bp"].clip(upper=0)}), lag=5)
    R["asym"] = dict(b=up["b"], t=up["t"])
    R["investor_corr"] = {f"외국인-{INV[k]}": float(d["frgn_bp"].corr(d[k + "_bp"])) for k in ("prsn", "orgn", "etc_corp")}
    # 3) 선행·후행
    R["flow_autocorr"] = {str(L): float(d["frgn_bp"].autocorr(L)) for L in (1, 5, 20)}
    fb = ols(d["frgn_bp"], pd.DataFrame({"ret_1": d["ret"].shift(1) * 100, "flow_1": d["frgn_bp"].shift(1), "fx_1": d["fx_ret"].shift(1) * 100}), lag=5)
    R["feedback"] = dict(b=fb["b"], t=fb["t"], r2=fb["r2"])
    pred = {}
    for h in (1, 5, 20, 60):
        fwd = (d["idx"].shift(-h) / d["idx"] - 1) * 100
        row = {}
        for nm, x in (("당일 순매수", d["frgn_bp"]), ("5일 누적", d["frgn_bp"].rolling(5).sum()), ("20일 누적", d["frgn_bp"].rolling(20).sum()), ("60일 누적", d["frgn_bp"].rolling(60).sum())):
            z = (x - x.rolling(750, min_periods=250).mean()) / x.rolling(750, min_periods=250).std()
            r_ = ols(fwd, pd.DataFrame({"z": z, "ret_past": d["ret"].rolling(20).sum() * 100}), lag=max(h - 1, 5))
            row[nm] = dict(b=r_["b"]["z"], t=r_["t"]["z"], r2=r_["r2"], n=r_["n"])
        pred[str(h)] = row
    R["predict"] = pred
    # 4) 누적 수급 5분위별 이후 수익률·상승 확률
    rows = []
    for win in (20, 60):
        x = d["frgn_bp"].rolling(win).sum()
        z = (x - x.rolling(750, min_periods=250).mean()) / x.rolling(750, min_periods=250).std()
        q = pd.cut(z, [-np.inf, -1.5, -0.5, 0.5, 1.5, np.inf], labels=["강한 순매도(z<-1.5)", "순매도", "중립", "순매수", "강한 순매수(z>1.5)"])
        for h in (20, 60, 120):
            fwd = d["idx"].shift(-h) / d["idx"] - 1
            base, bh = fwd.mean(), (fwd > 0).mean()
            for lab in q.cat.categories:
                s = fwd[q == lab].dropna()
                if len(s) < 30:
                    continue
                x_ = (q == lab).astype(float).where(fwd.notna() & z.notna())
                t = ols(fwd * 100, pd.DataFrame({"d": x_}), lag=h - 1)["t"]["d"]
                rows.append(dict(market=mk, window=win, h=h, bucket=lab, days=len(s), mean=float(s.mean()), up_prob=float((s > 0).mean()), base_mean=float(base), base_up=float(bh), t_vs_rest=float(t)))
    pd.DataFrame(rows).to_csv(f"reports/flows_buckets_{mk}.csv", index=False)
    # 5) 환율
    R["fx"] = dict(corr_same_day=float(d["frgn_bp"].corr(d["fx_ret"])), corr_weekly=float(d["frgn_bp"].rolling(5).sum().iloc[::5].corr(d["fx_ret"].rolling(5).sum().iloc[::5])),
                   corr_monthly=float(d["frgn_bp"].rolling(21).sum().iloc[::21].corr(d["fx_ret"].rolling(21).sum().iloc[::21])))
    fxp = ols(d["frgn_bp"].rolling(5).sum().shift(-5), pd.DataFrame({"fx_5": d["fx_ret"].rolling(5).sum() * 100, "flow_5": d["frgn_bp"].rolling(5).sum()}), lag=5)
    R["fx_lead"] = dict(b=fxp["b"], t=fxp["t"])
    # 6) 시기별
    per = {}
    for nm, a, b in (("2013~2019", "2013", "2019"), ("2020~2021", "2020", "2021"), ("2022~2024", "2022", "2024"), ("2025", "2025", "2025"), ("2026", "2026", "2026")):
        s = d.loc[a:b]
        if len(s) < 100:
            continue
        o = ols(s["ret"] * 100, s[["frgn_bp"]], lag=5)
        per[nm] = dict(days=len(s), corr=float(s["ret"].corr(s["frgn_bp"])), slope=o["b"]["frgn_bp"], r2=o["r2"], net_trn=float(s["frgn"].sum() / 1e12),
                       index_ret=float(s["idx"].iloc[-1] / s["idx"].iloc[0] - 1), corr_prsn=float(s["ret"].corr(s["prsn_bp"])), corr_orgn=float(s["ret"].corr(s["orgn_bp"])),
                       corr_m=float(s["ret"].rolling(21).sum().iloc[::21].corr(s["frgn_bp"].rolling(21).sum().iloc[::21])))
    R["periods"] = per
    roll = pd.DataFrame({"corr_250": d["ret"].rolling(250).corr(d["frgn_bp"]), "cum_frgn_trn": d["frgn"].cumsum() / 1e12, "idx": d["idx"]})
    roll.iloc[::5].to_csv(f"reports/flows_rolling_{mk}.csv")
    # 7) 현재
    x20, x60 = d["frgn_bp"].rolling(20).sum(), d["frgn_bp"].rolling(60).sum()
    zf = lambda x: float(((x - x.rolling(750, min_periods=250).mean()) / x.rolling(750, min_periods=250).std()).iloc[-1])
    R["now"] = dict(date=str(d.index[-1].date()), net_20d_trn=float(d["frgn"].iloc[-20:].sum() / 1e12), net_60d_trn=float(d["frgn"].iloc[-60:].sum() / 1e12),
                    z20=zf(x20), z60=zf(x60), mcap_trn=float(d["mcap"].iloc[-1] / 1e12), index=float(d["idx"].iloc[-1]))
    return R


if __name__ == "__main__":
    out = {mk: analyse(mk) for mk in ("KSP", "KSQ")}
    json.dump(out, open("reports/flows_market.json", "w"), ensure_ascii=False, indent=1)
    k = out["KSP"]
    for key in ("buy_day_share", "flow_sd_bp", "avg_abs_flow_trn", "contemp_corr", "contemp_ols", "contemp_ols_2", "asym", "investor_corr", "flow_autocorr", "feedback", "fx", "fx_lead", "periods", "now"):
        print(key, json.dumps(k[key], ensure_ascii=False))
    for h, row in k["predict"].items():
        print("predict h=", h, {n: (round(v["b"], 3), round(v["t"], 2)) for n, v in row.items()})
    b = pd.read_csv("reports/flows_buckets_KSP.csv")
    print(b.round(3).to_string(index=False))
    print(pd.DataFrame(k["yearly"]).T.loc[2013:].to_string())
