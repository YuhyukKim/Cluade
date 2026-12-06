"""인서울부동산 단지 레이어 데이터 → data/inseoul/complexes.json

1) data/trades/<구코드>/<YYYYMM>.csv(국토부 매매 실거래 상세)에서 최근 N개월(기본 12) 거래를 읽는다. 해제 거래(cdealType=O)는 뺀다.
2) 단지 단위로 묶는다. 키는 aptSeq(국토부 단지 일련번호)이고, 없으면 구·법정동·지번·단지명이다.
3) 지번 주소를 좌표로 바꾼다. VWORLD_API_KEY가 있으면 VWorld 지오코더, 없고 KAKAO_REST_API_KEY가 있으면 카카오 주소검색을 쓴다.
   결과는 data/inseoul/geocode.json에 캐시해서 다음 실행 때는 새 단지만 조회한다.
4) 좌표가 있는 단지만 complexes.json에 쓴다. 키는 파일·로그에 남기지 않는다.
"""
import csv, glob, json, os, sys, time, datetime as dt, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "inseoul")
GU = {"11110":"종로구","11140":"중구","11170":"용산구","11200":"성동구","11215":"광진구","11230":"동대문구","11260":"중랑구","11290":"성북구","11305":"강북구","11320":"도봉구","11350":"노원구","11380":"은평구","11410":"서대문구","11440":"마포구","11470":"양천구","11500":"강서구","11530":"구로구","11545":"금천구","11560":"영등포구","11590":"동작구","11620":"관악구","11650":"서초구","11680":"강남구","11710":"송파구","11740":"강동구"}
MONTHS = int(os.environ.get("INSEOUL_MONTHS", "12"))
VKEY = os.environ.get("VWORLD_API_KEY", "").strip()
VDOMAIN = os.environ.get("VWORLD_DOMAIN", "").strip() or "https://seoul-redevelopment-map-yuhyu.whisky88.chatgpt.site"
KKEY = os.environ.get("KAKAO_REST_API_KEY", "").strip()

def month_list():
    t = dt.date.today()
    y, m = t.year, t.month
    out = []
    for _ in range(MONTHS):
        out.append(f"{y}{m:02d}")
        m -= 1
        if m == 0: y, m = y - 1, 12
    return sorted(out)

def num(s):
    try: return float(str(s).replace(",", "").strip())
    except ValueError: return None

def load():
    months = month_list()
    cx, missing = {}, []
    for code, gu in GU.items():
        files = [os.path.join(ROOT, "data", "trades", code, f"{ym}.csv") for ym in months]
        have = [f for f in files if os.path.exists(f)]
        if not have: missing.append(gu); continue
        for f in have:
            with open(f, encoding="utf-8-sig") as fh:
                for r in csv.DictReader(fh):
                    if (r.get("cdealType") or "").strip().upper() == "O": continue
                    price, area = num(r.get("dealAmount")), num(r.get("excluUseAr"))
                    if not price or not area: continue
                    seq = (r.get("aptSeq") or "").strip()
                    dong, jibun, name = (r.get("umdNm") or "").strip(), (r.get("jibun") or "").strip(), (r.get("aptNm") or "").strip()
                    key = seq or f"{code}|{dong}|{jibun}|{name}"
                    c = cx.get(key)
                    if c is None:
                        c = cx[key] = {"id": key, "name": name, "gu": gu, "dong": dong, "jibun": jibun,
                                       "by": int(num(r.get("buildYear")) or 0) or None, "t": []}
                    d = f"{r['dealYear']}-{int(r['dealMonth']):02d}-{int(r['dealDay']):02d}"
                    c["t"].append([d, int(price), round(area, 2), int(num(r.get("floor")) or 0)])
                    if d >= max(x[0] for x in c["t"]):      # 이름·지번은 최근 거래 기준
                        c["name"], c["jibun"], c["dong"] = name or c["name"], jibun or c["jibun"], dong or c["dong"]
    return months, cx, missing

def get_json(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            if i == 2: return None
            time.sleep(1 + i)

def vworld(addr):
    q = urllib.parse.urlencode({"service": "address", "request": "getcoord", "version": "2.0", "crs": "epsg:4326",
        "address": addr, "refine": "true", "simple": "true", "format": "json", "type": "parcel", "key": VKEY, "domain": VDOMAIN})
    j = get_json("https://api.vworld.kr/req/address?" + q)
    if not j: return "retry"
    st = j.get("response", {}).get("status")
    if st == "OK":
        p = j["response"]["result"]["point"]; return [round(float(p["y"]), 6), round(float(p["x"]), 6)]
    if st == "NOT_FOUND": return None
    err = j.get("response", {}).get("error", {}).get("code")
    print("VWorld 오류:", err); return "error"

def kakao(addr):
    j = get_json("https://dapi.kakao.com/v2/local/search/address.json?" + urllib.parse.urlencode({"query": addr}),
                 {"Authorization": f"KakaoAK {KKEY}"})
    if j is None: return "retry"
    docs = j.get("documents") or []
    if not docs: return None
    return [round(float(docs[0]["y"]), 6), round(float(docs[0]["x"]), 6)]

def main():
    os.makedirs(OUT, exist_ok=True)
    months, cx, missing = load()
    print(f"기간 {months[0]}~{months[-1]} · 단지 {len(cx):,}개 · 거래 {sum(len(c['t']) for c in cx.values()):,}건")
    if missing: print("거래 파일 없는 구:", ", ".join(missing))
    gpath = os.path.join(OUT, "geocode.json")
    geo = json.load(open(gpath, encoding="utf-8")) if os.path.exists(gpath) else {}
    fn = vworld if VKEY else kakao if KKEY else None
    if fn is None: print("좌표 키(VWORLD_API_KEY 또는 KAKAO_REST_API_KEY)가 없어 캐시에 있는 좌표만 씁니다.")
    addr_of = lambda c: f"서울특별시 {c['gu']} {c['dong']} {c['jibun']}".strip()
    todo = sorted({addr_of(c) for c in cx.values() if c["jibun"] and addr_of(c) not in geo})
    errors = 0
    if fn and todo:
        print(f"좌표 조회 {len(todo):,}건")
        with ThreadPoolExecutor(6) as ex:
            for i, (a, p) in enumerate(zip(todo, ex.map(fn, todo))):
                if p in ("retry", "error"): errors += 1; continue
                geo[a] = p
                if i % 500 == 0:
                    json.dump(geo, open(gpath, "w", encoding="utf-8"), ensure_ascii=False)
                    print(f"  {i:,}/{len(todo):,}")
                if errors > 50 and errors > i * 0.5: sys.exit("좌표 조회 실패가 많습니다. 키 권한·domain 값을 확인하세요.")
    json.dump(geo, open(gpath, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    out = []
    for c in cx.values():
        p = geo.get(addr_of(c))
        if not p: continue
        c["ll"] = p
        c["t"].sort(reverse=True)
        out.append(c)
    out.sort(key=lambda c: (c["gu"], c["dong"], c["name"]))
    json.dump({"asof": months[-1], "from": months[0], "builtAt": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               "source": "국토교통부 아파트 매매 실거래가 상세(해제 거래 제외) · 좌표: " + ("VWorld" if VKEY else "카카오" if KKEY else "캐시"),
               "total": len(cx), "located": len(out), "missingGu": missing, "complexes": out},
              open(os.path.join(OUT, "complexes.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"좌표 있는 단지 {len(out):,} / {len(cx):,} · 조회 실패 {errors}")

if __name__ == "__main__":
    main()
