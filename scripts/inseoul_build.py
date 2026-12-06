"""인서울부동산 사이트 만들기 → inseoul/site/ (index.html, dong.json, cx/<구코드>.json, cx/meta.json)

입력: data/trades/<구코드>/<YYYYMM>.csv (국토부 아파트 매매 실거래가 상세, apt-trades 워크플로가 받는다)
1) 구별 지표를 실거래에서 직접 계산한다 (해제 거래 cdealType=O 제외).
   - 기준 3개월 R = 지난달까지 3개월, P = 그 직전 3개월, Y = 전년 같은 3개월
   - 전용 평당가 = 거래가 ÷ (전용면적 ÷ 3.3058)의 중위값, 1년·3개월 변동 = R 대 Y·P 중위값
   - 서울 전체 변동률 = 구별 변동률의 거래 건수 가중평균 (구성 효과 제거)
   - 59㎡·84㎡ 중위가 = 전용 58~61㎡, 83~86㎡ 거래가 중위값, 거래량 = R 건수(전년 동기 대비)
2) 최근 12개월 거래를 단지(aptSeq) 단위로 묶는다.
3) VWORLD_API_KEY가 있으면 지번 주소를 좌표로 바꾼다. 결과는 data/inseoul/geocode.json에 캐시한다.
   키는 파일·로그에 남기지 않는다. 키가 없으면 캐시에 있는 좌표만 쓴다(없는 구는 지도 대신 목록).
"""
import csv, json, os, sys, time, statistics as st, datetime as dt, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TR = os.path.join(ROOT, "data", "trades")
SRC = os.path.join(ROOT, "inseoul")
SITE = os.path.join(SRC, "site")
GEOC = os.path.join(ROOT, "data", "inseoul", "geocode.json")
GU = {"11110":"종로구","11140":"중구","11170":"용산구","11200":"성동구","11215":"광진구","11230":"동대문구","11260":"중랑구","11290":"성북구","11305":"강북구","11320":"도봉구","11350":"노원구","11380":"은평구","11410":"서대문구","11440":"마포구","11470":"양천구","11500":"강서구","11530":"구로구","11545":"금천구","11560":"영등포구","11590":"동작구","11620":"관악구","11650":"서초구","11680":"강남구","11710":"송파구","11740":"강동구"}
VKEY = os.environ.get("VWORLD_API_KEY", "").strip()
VDOMAIN = os.environ.get("VWORLD_DOMAIN", "").strip()
PY = 3.3058

def shift(ym, k):
    o = int(ym[:4]) * 12 + int(ym[4:]) - 1 + k
    return f"{o // 12}{o % 12 + 1:02d}"

def num(s):
    try: return float(str(s).replace(",", "").strip())
    except ValueError: return None

def read(code, ym):
    f = os.path.join(TR, code, f"{ym}.csv")
    if not os.path.exists(f): return None
    out = []
    with open(f, encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if (r.get("cdealType") or "").strip().upper() == "O": continue
            p, a = num(r.get("dealAmount")), num(r.get("excluUseAr"))
            if not p or not a: continue
            out.append({"d": f"{r['dealYear']}-{int(r['dealMonth']):02d}-{int(r['dealDay']):02d}", "p": int(p), "a": round(a, 2),
                        "fl": int(num(r.get("floor")) or 0), "dong": (r.get("umdNm") or "").strip(), "jibun": (r.get("jibun") or "").strip(),
                        "name": (r.get("aptNm") or "").strip(), "seq": (r.get("aptSeq") or "").strip(), "by": int(num(r.get("buildYear")) or 0) or None})
    return out

def med(xs, n=1): return round(st.median(xs), 1) if len(xs) >= n else None
def chg(a, b): return round((a / b - 1) * 100, 1) if a and b else None

def metrics(R, P, Y):
    ppp = lambda ts: [t["p"] / (t["a"] / PY) for t in ts]
    band = lambda ts, lo, hi: [t["p"] for t in ts if lo <= t["a"] < hi]
    m = med(ppp(R), 5)
    return {"ppp": m, "year": chg(m, med(ppp(Y), 20)), "quarter": chg(m, med(ppp(P), 20)),
            "p59": med(band(R, 58, 61), 5), "p84": med(band(R, 83, 86), 5),
            "tx": len(R), "tx_chg": chg(len(R), len(Y)) if len(Y) >= 20 else None}

def vworld(addr):
    q = {"service": "address", "request": "getcoord", "version": "2.0", "crs": "epsg:4326", "address": addr,
         "refine": "true", "simple": "true", "format": "json", "type": "parcel", "key": VKEY}
    if VDOMAIN: q["domain"] = VDOMAIN
    for i in range(3):
        try:
            with urllib.request.urlopen("https://api.vworld.kr/req/address?" + urllib.parse.urlencode(q), timeout=20) as r:
                j = json.loads(r.read().decode("utf-8")).get("response", {})
            if j.get("status") == "OK":
                p = j["result"]["point"]; return [round(float(p["y"]), 6), round(float(p["x"]), 6)]
            if j.get("status") == "NOT_FOUND": return None
            return "error:" + str(j.get("error", {}).get("code"))
        except Exception:
            time.sleep(1 + i)
    return "retry"

def main():
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))
    cur = f"{now.year}{now.month:02d}"
    asof = os.environ.get("INSEOUL_ASOF") or shift(cur, -1)          # 지난달 = 마지막으로 한 달이 다 찬 달
    Rm = [shift(asof, -k) for k in (2, 1, 0)]; Pm = [shift(m, -3) for m in Rm]; Ym = [shift(m, -12) for m in Rm]
    D6 = [shift(asof, -k) for k in range(5, -1, -1)]
    C12 = [shift(cur, -k) for k in range(11, -1, -1)]
    need = sorted(set(Rm + Pm + Ym + D6 + C12))
    data, missing = {}, []
    for code in GU:
        data[code] = {m: read(code, m) for m in need}
        if any(data[code][m] is None for m in Rm + Ym): missing.append(GU[code])
    if missing: print("기준·전년 3개월 파일이 빠진 구(변동률 미표시 가능):", ", ".join(missing))
    pick = lambda code, ms: [t for m in ms for t in (data[code][m] or [])]

    # 1) 구별 지표
    gus, allR, allP, allY = [], [], [], []
    for code, name in GU.items():
        R, P, Y = pick(code, Rm), pick(code, Pm), pick(code, Ym)
        allR += R; allP += P; allY += Y
        g = {"name": name, "code": code, **metrics(R, P, Y), "_wy": len(R) + len(Y), "_wq": len(R) + len(P)}
        by = {}
        for t in pick(code, D6): by.setdefault(t["dong"], []).append(t["p"] / (t["a"] / PY))
        g["dongs"] = sorted(({"name": d, "ppp": med(v), "n": len(v)} for d, v in by.items() if len(v) >= 3), key=lambda x: -x["ppp"])
        gus.append(g)
    gus = [g for g in gus if g["ppp"]]
    gus.sort(key=lambda g: -g["ppp"])
    fmt = lambda m: f"{m[:4]}.{m[4:]}"
    label = f"{fmt(Rm[0])}~{Rm[-1][4:]} 계약분"

    # 2) 단지 묶기 + 3) 좌표
    geo = json.load(open(GEOC, encoding="utf-8")) if os.path.exists(GEOC) else {}
    cx_by_gu = {}
    for code, name in GU.items():
        cx = {}
        for t in pick(code, C12):
            k = t["seq"] or f"{t['dong']}|{t['jibun']}|{t['name']}"
            c = cx.setdefault(k, {"n": t["name"], "d": t["dong"], "j": t["jibun"], "by": t["by"], "t": [], "last": ""})
            c["t"].append([t["d"], t["p"], t["a"], t["fl"]])
            if t["d"] >= c["last"]: c.update(last=t["d"], n=t["name"] or c["n"], d=t["dong"] or c["d"], j=t["jibun"] or c["j"])
        cx_by_gu[code] = list(cx.values())
    addr = lambda name, c: f"서울특별시 {name} {c['d']} {c['j']}".strip()
    todo = sorted({addr(GU[code], c) for code, cs in cx_by_gu.items() for c in cs if c["j"] and addr(GU[code], c) not in geo})
    if VKEY and todo:
        print(f"좌표 조회 {len(todo):,}건"); errs = {}
        with ThreadPoolExecutor(6) as ex:
            for i, (a, p) in enumerate(zip(todo, ex.map(vworld, todo))):
                if isinstance(p, str): errs[p] = errs.get(p, 0) + 1
                else: geo[a] = p
                if i and i % 1000 == 0: print(f"  {i:,}/{len(todo):,}")
        if errs: print("좌표 조회 실패:", errs)
        os.makedirs(os.path.dirname(GEOC), exist_ok=True)
        json.dump(geo, open(GEOC, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        if sum(errs.values()) > len(todo) * 0.5: sys.exit("좌표 조회가 절반 넘게 실패했습니다. 키의 지오코더 권한과 VWORLD_DOMAIN(발급 때 넣은 서비스 URL)을 확인하세요.")
    elif todo:
        print(f"VWORLD_API_KEY가 없어 좌표 없는 주소 {len(todo):,}건은 건너뜁니다.")

    os.makedirs(os.path.join(SITE, "cx"), exist_ok=True)
    meta = {"asof": C12[-1], "from": C12[0], "total": 0, "located": 0, "trades": 0, "gu": {}}
    danji = {}
    for code, cs in cx_by_gu.items():
        if not cs: continue
        rows = []
        for c in cs:
            c["t"].sort(reverse=True)
            ll = geo.get(addr(GU[code], c))
            rows.append([c["n"], c["d"], c["by"], ll[0] if ll else None, ll[1] if ll else None, c["t"]])
        rows.sort(key=lambda r: -len(r[5]))
        json.dump(rows, open(os.path.join(SITE, "cx", f"{code}.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        loc, n = sum(1 for r in rows if r[3] is not None), sum(len(r[5]) for r in rows)
        meta["gu"][code] = {"name": GU[code], "complexes": len(rows), "located": loc, "trades": n}
        meta["total"] += len(rows); meta["located"] += loc; meta["trades"] += n; danji[code] = len(rows)
    json.dump(meta, open(os.path.join(SITE, "cx", "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    for g in gus: g["danji"] = danji.get(g["code"], 0)

    # 서울 전체 변동률은 구별 변동률을 거래 건수로 가중평균한다. 전체 중위값끼리 비교하면
    # 싼 구의 거래 비중이 늘어난 것만으로도 내린 것처럼 보이기 때문이다(구성 효과).
    seoul = metrics(allR, allP, allY)
    wavg = lambda k, w: (lambda xs: round(sum(g[k] * g[w] for g in xs) / sum(g[w] for g in xs), 1) if xs else None)([g for g in gus if g[k] is not None])
    seoul["year"], seoul["quarter"] = wavg("year", "_wy"), wavg("quarter", "_wq")
    for g in gus: g.pop("_wy"); g.pop("_wq")
    market = {"asof": asof, "label": label, "seoul": seoul, "gu": gus}
    html = open(os.path.join(SRC, "template.html"), encoding="utf-8").read()
    html = html.replace("__MARKET__", json.dumps(market, ensure_ascii=False, separators=(",", ":"))) \
               .replace("__GEO__", open(os.path.join(SRC, "gu.json"), encoding="utf-8").read()).replace("__ASOF__", label)
    open(os.path.join(SITE, "index.html"), "w", encoding="utf-8").write(html)
    open(os.path.join(SITE, "dong.json"), "w", encoding="utf-8").write(open(os.path.join(SRC, "dong.json"), encoding="utf-8").read())
    s = market["seoul"]
    print(f"{label} · 서울 전용 평당가 {s['ppp']:,.0f}만 · 1년 {s['year']}% · 3개월 {s['quarter']}% · 거래 {s['tx']:,}건")
    print(f"단지 {meta['total']:,}개(좌표 {meta['located']:,}) · 12개월 거래 {meta['trades']:,}건 · 구 {len(gus)}개")

if __name__ == "__main__":
    main()
