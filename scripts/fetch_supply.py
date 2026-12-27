"""건축물대장 전유공용면적(국토교통부 건축HUB getBrExposPubuseAreaInfo) 조회 시험 → data/supply/_probe.json.gz

환경변수 DATA_GO_KR_KEY: data.go.kr 일반 인증키. 파일·로그에는 키와 요청 주소를 남기지 않는다(오류는 상태 코드와 결과 메시지만).
"""
import gzip, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrExposPubuseAreaInfo"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.environ.get("DATA_GO_KR_KEY", "").strip()
KEY = RAW if "%" in RAW else urllib.parse.quote(RAW, safe="")
LOTS = ["1165010700100200043", "1168011800105270000", "1165010700100180001", "1168010600103160000", "1171010700109130000", "1174010200106930000", "1168011800104670000", "1117013100108100000", "1144010100107770000", "1147010100103290000", "1171010100100270000", "1171011100100890000", "1135010500106700000", "1165010800116850000", "1171010100100190000", "1171010800101500000", "1141012000103850000", "1165010600100600003", "1165010700100020012", "1117012900104120000", "1132010500100540000", "1171010200100170000", "1121510700105300000", "1171011200101600000", "1141011800104560000", "1120011100107000000", "1126010100115440000", "1165010700100460000", "1162010100117190000", "1123010200107970000", "1150010900108720000", "1132010700104430001", "1153010200101040006", "1174010500103340003", "1120010500107970003", "1123010600105720000", "1168011800109570011", "1123010600105790000", "1150010600106710013", "1132010500200690001"]
F = ("mgmBldrgstPk", "dongNm", "hoNm", "flrGbCdNm", "flrNoNm", "exposPubuseGbCdNm", "mainAtchGbCdNm", "mainPurpsCdNm", "etcPurps", "area")

def clean(s):
    for k in (RAW, KEY, urllib.parse.unquote(RAW)):
        if k: s = s.replace(k, "***")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()[:160]

def call(p, page=1, rows=100, **extra):
    q = {"sigunguCd": p[:5], "bjdongCd": p[5:10], "platGbCd": "1" if p[10] == "2" else "0", "bun": p[11:15], "ji": p[15:19],
         "numOfRows": rows, "pageNo": page, "_type": "json", **extra}
    t = time.time(); out = {"lot": p, "page": page, "rows": rows, **extra}
    for i in range(3):
        try:
            with urllib.request.urlopen(f"{URL}?serviceKey={KEY}&{urllib.parse.urlencode(q)}", timeout=30) as r: body = r.read().decode("utf-8", "replace")
            try: j = json.loads(body)["response"]
            except Exception: out["err"] = clean(body); return out
            b = j.get("body") or {}; it = b.get("items") or {}; it = it.get("item", []) if isinstance(it, dict) else []
            it = it if isinstance(it, list) else [it]
            out.update(code=j["header"].get("resultCode"), msg=clean(str(j["header"].get("resultMsg"))), total=b.get("totalCount"), n=len(it),
                       items=[[x.get(k) for k in F] for x in it], bld=(it[0].get("bldNm") if it else None), kind=(it[0].get("regstrKindCdNm") if it else None))
            out["sec"] = round(time.time() - t, 2); return out
        except urllib.error.HTTPError as e:
            out["err"] = f"HTTP {e.code} " + clean(e.read().decode("utf-8", "replace"))
            if e.code in (401, 403): return out
        except Exception as e: out["err"] = type(e).__name__
        time.sleep(1 + i)
    return out

if not RAW: sys.exit("DATA_GO_KR_KEY 가 없습니다.")
first = call(LOTS[0]); res = [first]
print("첫 조회:", first.get("code"), first.get("msg"), "전체", first.get("total"), "오류", first.get("err"))
if "items" in first:
    with ThreadPoolExecutor(4) as ex: res += list(ex.map(call, LOTS[1:]))
    more = [(r["lot"], max(2, int(r["total"]) // 200)) for r in res if int(r.get("total") or 0) > 100]
    with ThreadPoolExecutor(4) as ex: res += list(ex.map(lambda a: call(*a), more))
    big = call(LOTS[0], 1, 1000); big["items"] = len(big.get("items") or []); res.append(big)            # 한 번에 1,000줄이 되는지
    x = first["items"][0]
    res.append(call(LOTS[0], 1, 100, dongNm=x[1] or "")); res.append(call(LOTS[0], 1, 100, dongNm=x[1] or "", hoNm=x[2] or ""))
s = json.dumps(res, ensure_ascii=False, separators=(",", ":"))
assert not any(k and k in s for k in (RAW, KEY, urllib.parse.unquote(RAW))), "결과에 인증키가 섞여 저장하지 않습니다."
os.makedirs(os.path.join(ROOT, "data", "supply"), exist_ok=True)
with gzip.GzipFile(os.path.join(ROOT, "data", "supply", "_probe.json.gz"), "wb", mtime=0) as f: f.write(s.encode("utf-8"))
print("조회", len(res), "성공", sum("items" in r for r in res))
