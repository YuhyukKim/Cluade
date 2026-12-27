"""건축물대장 전유공용면적(국토교통부 건축HUB getBrExposPubuseAreaInfo) → data/supply/<구코드>.json

실거래 자료에는 전용면적만 있다. 공급면적(전용 + 계단·복도·벽체 같은 주거공용)을 알 수 있게 가구별 공용면적을 용도별로 모은다.
- 대상: data/trades에 거래가 있는 서울 필지. 최근 12개월 거래가 많은 필지부터, 그다음 그 전에만 거래된 필지를 받는다. 이미 받은 필지는 건너뛴다.
- 한 필지에서 1쪽(100줄, 열 가구 안팎)을 받고, 거래의 95%를 차지하는 전용면적이 나올 때까지 띄엄띄엄 몇 쪽을 더 받는다. 모든 가구를 받지는 않는다.
- 한 가구의 줄이 여러 쪽에 흩어져 있는 대장도 있다(큰 단지, 새 단지). 공용 줄이 빠진 면적은 그 동·호만 다시 물어 전체 줄을 받는다.
- 전에 받은 필지에 아직 안 나온 면적이 있으면 쪽을 더 본다(한 번에 DEEP쪽, 세 번까지).
- 그 필지에 대장이 없으면 같은 본번 전체에서 찾되, 전용면적이 거래와 맞을 때만 쓴다.
- 서버가 느리고 자주 끊긴다. 빈 응답·끊김은 다시 시도하고, 하루 한도(DAILY)나 시간(MINUTES)이 차면 저장하고 끝낸다. 다음 실행이 이어서 받는다.
- 짧은 시간에 많이 부르면 한도 응답이 나오거나 응답이 아예 끊긴다. 초당 RATE번까지만 부르고, 막히면 모두 함께 30초·1분·2분·4분·8분 쉰다.
- 끝나는 값: 0 = 시간이 차서 멈춤(남은 필지 있음), 4 = 막혀 있어 하나도 못 받음, 3 = 오늘 할 일이 끝남(다 받음·하루 한도 참), 1 = 인증키 문제.

파일 모양: {"labels": ["주|지상|계단실,승강기,홀", ...],
           "lots": {필지 19자리: {"t": 대장 줄 수, "p": 받은 쪽 수, "at": 받은 날, "b": 본번으로 찾았으면 1, "d": 동·호로 묻거나 쪽을 더 본 횟수,
                                "u": [[전용면적, 본 가구 수, [[용도 번호, 면적], ...]], ...]}}}
환경변수 DATA_GO_KR_KEY: data.go.kr 일반 인증키. 파일·로그에는 키와 요청 주소를 남기지 않는다.
"""
import collections, csv, datetime as dt, gzip, http.client, json, os, re, sys, threading, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

HOST = os.environ.get("SUPPLY_HOST", "https://apis.data.go.kr")            # 시험할 때만 바꾼다
PATH = "/1613000/BldRgstHubService/getBrExposPubuseAreaInfo"
ROOT = os.environ.get("SUPPLY_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRADES, OUT = os.path.join(ROOT, "data", "trades"), os.path.join(ROOT, "data", "supply")
STATUS = os.path.join(OUT, "_status.json")
DAILY = int(os.environ.get("DAILY", "9700"))                               # 하루 한도 10,000회보다 조금 적게
MINUTES = float(os.environ.get("MINUTES", "20"))
THREADS = int(os.environ.get("THREADS", "6"))
RATE = float(os.environ.get("RATE", "4"))                                  # 초당 부르는 횟수
ROWS, TRIES, AGAIN_DAYS, DEEP = 100, 5, 30, 12                             # ROWS: 더 크게 요청해도 한 번에 100줄까지만 준다. AGAIN_DAYS: 대장에 없던 필지를 다시 찾아보는 간격
RAW = os.environ.get("DATA_GO_KR_KEY", "").strip()
KEY = RAW if "%" in RAW else urllib.parse.quote(RAW, safe="")
KST = dt.timezone(dt.timedelta(hours=9)); TODAY = dt.datetime.now(KST).strftime("%Y-%m-%d")
END = time.time() + MINUTES * 60
lock, local, tally = threading.Lock(), threading.local(), collections.Counter()

class Stop(Exception): pass                                                # 한도·시간이 차서 멈춤
class Miss(Exception): pass                                                # 여러 번 해도 못 받음(다음에 다시)
state = {"day": TODAY, "calls": 0, "why": "", "full": 0, "bad": 0, "until": 0, "next": 0}   # full: 이어서 쉰 횟수, bad: 이어서 실패한 횟수, until: 이때까지 쉰다, next: 다음에 부를 수 있는 때
limits = []                                                                # 막힌 시각과 까닭

def clean(t):
    """응답 문구를 진행 상황에 남길 때: 인증키로 보일 만한 긴 글자는 지운다"""
    return re.sub(r"\s+", " ", re.sub(r"[A-Za-z0-9+/=%]{25,}", "…", re.sub(r"<[^>]*>", " ", t))).strip()[:160]

def halt(why):
    with lock:
        if not state["why"]: state["why"] = why
    raise Stop

def blocked(t, text):
    """막혔다: 모든 스레드가 함께 쉰다. t = 요청을 보낸 때(쉬기 전에 보낸 요청의 실패는 다시 세지 않는다)"""
    with lock:
        if t < state["until"]: return
        state["full"] = min(state["full"] + 1, 5); state["bad"] = 0; state["until"] = time.time() + 15 * 2 ** state["full"]
        limits.append(f"{dt.datetime.now(KST):%H:%M:%S} {state['calls']}회 {text}")

def failed(t, name):
    with lock: tally[name] += 1; state["bad"] += 1; n = state["bad"]
    if n >= THREADS * 2: blocked(t, f"잇따른 실패 {name}")

def turn():
    """부를 차례를 기다린다(초당 RATE번)"""
    with lock: t = max(time.time(), state["next"]); state["next"] = t + 1 / RATE
    time.sleep(max(0, t - time.time()))

def one(q):
    """요청 한 번 → (상태 코드, 본문). 연결은 스레드마다 이어서 쓴다"""
    c = getattr(local, "c", None)
    if c is None:
        u = urllib.parse.urlsplit(HOST)
        c = local.c = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.netloc, timeout=30)
    try:
        c.request("GET", f"{PATH}?serviceKey={KEY}&{urllib.parse.urlencode(q)}", headers={"Accept-Encoding": "gzip", "User-Agent": "Mozilla/5.0"})
        r = c.getresponse(); b = r.read()
        if (r.getheader("Content-Encoding") or "") == "gzip": b = gzip.decompress(b)
        return r.status, b.decode("utf-8", "replace")
    except Exception:
        c.close(); local.c = None; raise

def get(lot, page, whole=False, unit=None):
    """대장 한 쪽 → (줄 목록, 전체 줄 수). whole이면 부번을 빼고 본번 전체에서, unit=(동, 호)이면 그 가구만 찾는다"""
    q = {"sigunguCd": lot[:5], "bjdongCd": lot[5:10], "platGbCd": "1" if lot[10] == "2" else "0", "bun": lot[11:15], "numOfRows": ROWS, "pageNo": page, "_type": "json"}
    if not whole: q["ji"] = lot[15:19]
    if unit: q.update({k: v for k, v in zip(("dongNm", "hoNm"), unit) if v})
    i = -1
    while (i := i + 1) < TRIES:
        if state["why"]: raise Stop
        if time.time() > END: halt("시간")
        while time.time() < state["until"]:
            if state["why"] or time.time() > END: halt("시간")
            time.sleep(min(2, max(.05, state["until"] - time.time())))
        turn()
        if time.time() < state["until"]: i -= 1; continue
        with lock: state["calls"] += 1; n = state["calls"]
        if n > DAILY: halt("한도")
        t = time.time()
        try: code, body = one(q)
        except Exception as e: failed(t, type(e).__name__); time.sleep(1 + 2 * i); continue
        with lock: tally["초"] += time.time() - t
        if code == 429 or "LIMITED_NUMBER_OF_SERVICE" in body or "quota" in body.lower()[:300]:
            with lock: tally["한도 응답"] += 1
            blocked(t, f"HTTP {code} {clean(body)}"); i -= 1; continue
        if code in (401, 403) or "SERVICE_KEY" in body or "DEADLINE_HAS_EXPIRED" in body or "UNREGISTERED" in body:
            m = re.search(r"[A-Z_]{12,60}", body); halt("인증키 " + (m.group(0) if m else str(code)))
        try: j = json.loads(body)["response"]; h, b = j["header"], j.get("body") or {}
        except Exception: failed(t, "빈 응답" if not body.strip() else f"HTTP {code}"); time.sleep(1 + 2 * i); continue
        if h.get("resultCode") not in ("00", "000"): tally[f"결과 {h.get('resultCode')}"] += 1; time.sleep(1 + 2 * i); continue
        it = b.get("items") or {}; it = it.get("item", []) if isinstance(it, dict) else []
        with lock: tally["성공"] += 1; state["full"] = state["bad"] = 0
        return (it if isinstance(it, list) else [it]), int(b.get("totalCount") or 0)
    raise Miss

def text(v): return re.sub(r"\s+", " ", str(v or "")).strip()

def units(rows, first, last, near=True):
    """한 쪽의 줄 → 가구별 [(전용면적, ((용도, 면적), ...), (동, 호))]. 쪽 끝에서 잘렸을 수 있는 첫 가구·마지막 가구는 버린다. near=False면 떨어져 있는 줄도 같은 가구로 모은다
    전유 줄 없이 공용 줄만 있는 가구가 둘 이상이면 줄이 흩어진 대장이다: 공용 줄을 믿지 않고 비워서 돌려준다"""
    g = []; at = {}; out = []; lone = 0
    for x in rows:
        k = (x.get("mgmBldrgstPk"), x.get("dongNm"), x.get("hoNm"))
        if g and g[-1][0] == k: g[-1][1].append(x)
        elif not near and k in at: at[k].append(x)
        else: g.append((k, [x])); at[k] = g[-1][1]
    for k, xs in g[0 if first else 1: None if last else -1]:
        e, c = 0.0, []
        for x in xs:
            a = float(x.get("area") or 0)
            if text(x.get("exposPubuseGbCdNm")) == "전유": e += a
            elif a: c.append((f"{text(x.get('mainAtchGbCdNm'))[:1]}|{text(x.get('flrGbCdNm'))}|{text(x.get('etcPurps')) or text(x.get('mainPurpsCdNm'))}", round(a, 3)))
        if e: out.append((round(e, 3), tuple(sorted(c)), (text(k[1]), text(k[2]))))
        else: lone += 1
    return [(e, (), u) for e, _, u in out] if near and lone > 1 else out

def full(found):
    """공용 줄이 다 있는 전용면적들: 주차장을 뺀 공용면적이 전용면적의 15% 이상이고, 주차장 줄이 있는 필지면 그 가구에도 주차장 줄이 있어야 한다"""
    park = lambda c: any("주차" in l for l, _ in c)
    some = any(park(c) for _, c in found)
    return {e for e, c in found if sum(a for l, a in c if "주차" not in l) >= e * .15 and (park(c) or not some)}

def thin(v):
    """받은 쪽에 견주어 설명되는 줄이 적은 필지: 줄이 흩어진 대장을 이어진 것으로 읽었을 수 있다"""
    return sum(k * (len(c) + 1) for _, k, c in v["u"]) < .6 * min(v["p"] * ROWS, v["t"])

def lack(need, sizes):
    """거래된 전용면적 가운데 sizes에 없는 것 → {면적: 거래 수}"""
    return {a: k for a, k in need.items() if not any(abs(a - e) <= .5 for e in sizes)}

def spread(n):
    """1..n 쪽을 고르게 퍼뜨린 순서: 1, 가운데, 1/4, 3/4, ..."""
    seen, d = {1}, 2; yield 1
    while len(seen) < n:
        for k in range(1, d, 2):
            p = 1 + round((n - 1) * k / d)
            if p not in seen: seen.add(p); yield p
        d *= 2
        if d > 4 * n:
            for p in range(1, n + 1):
                if p not in seen: seen.add(p); yield p

def lot_job(lot, need, old=None):
    """필지 하나. need = 거래된 전용면적별 건수, old = 전에 받은 것(있으면 이어서 쪽을 더 본다)"""
    trades = sum(need.values()); found, who, pages = collections.Counter(), {}, 0   # who: 전용면적 → 그 면적인 가구 하나의 (동, 호)
    if old:
        whole, total = bool(old.get("b")), old["t"]; n = -(-total // ROWS); again = thin(old) and not old.get("d")   # again: 처음부터 다시
        seen = 0 if again or old["p"] >= n else old["p"]; cap = seen + DEEP
        if not again: found.update({(e, tuple(c)): k for e, k, c in old["u"]})
    else:
        whole, seen, cap = False, 0, 2 if trades < 5 else 4 if trades < 30 else 7 if trades < 100 else 10
        rows, total = get(lot, 1)
        if not total:                                                      # 지번이 바뀐 새 단지 등: 같은 본번 전체에서
            whole = True; rows, total = get(lot, 1, True)
            if not total: return {"t": 0, "p": 0, "at": TODAY, "u": []}
        n = -(-total // ROWS)
    for p in spread(n):
        pages += 1
        if pages <= seen: continue
        if pages > cap: pages = cap; break
        if p > 1 or old: rows, _ = get(lot, p, whole)
        for e, c, u in units(rows, p == 1, p == n): found[(e, c)] += 1; who.setdefault(e, u)
        if sum(lack(need, full(found) | set(who)).values()) <= trades * .05: break
        if not old and pages >= 3 and len(lack(need, who)) == len(need): break   # 대장의 전용면적이 신고된 값과 다른 옛 단지
    asked = 0
    for a in sorted(m := lack(need, full(found)), key=lambda a: -m[a])[:10]:   # 면적은 나왔는데 공용 줄이 빠진 가구: 그 동·호만 다시
        e = min(who, key=lambda e: abs(e - a), default=0)
        if abs(e - a) > .5: continue
        asked = 1
        for x, c, _ in units(get(lot, 1, whole, who[e])[0], True, True, False):
            if abs(x - e) <= .02: found[(x, c)] += 1
    by = {}
    for (e, c), k in sorted(found.items(), key=lambda x: (not full([x[0]]), not any("주차" in l for l, _ in x[0][1]), -x[1])): by.setdefault(e, []).append((k, c))
    if whole: by = {e: v for e, v in by.items() if any(abs(a - e) <= .05 for a in need)}
    return {"t": total, "p": max(min(pages, n), old["p"] if old else 0), "at": TODAY, **({"b": 1} if whole else {}), **({"d": old.get("d", 0) + 1} if old else {"d": 1} if asked else {}), "u": [[e, k, c] for e, v in sorted(by.items()) for k, c in v[:2]]}

def targets():
    """거래된 필지 → [(필지, Counter(전용면적), 최근 12개월 거래인지)]. 최근 12개월에 거래가 없던 필지는 그 전 거래로"""
    y, m = map(int, TODAY[:7].split("-")); new, old = {}, {}
    since = f"{(y * 12 + m - 12) // 12}{(y * 12 + m - 12) % 12 + 1:02d}"
    for gu in sorted(os.listdir(TRADES)):
        if not re.fullmatch(r"11\d{3}", gu): continue
        for f in sorted(os.listdir(os.path.join(TRADES, gu))):
            T = new if f[:6] >= since else old
            for r in csv.DictReader(open(os.path.join(TRADES, gu, f), encoding="utf-8-sig")):
                s, u, b, c = ((r.get(k) or "").strip() for k in ("sggCd", "umdCd", "bonbun", "bubun"))
                if (r.get("cdealType") or "").strip().upper() == "O" or len(s) != 5 or len(u) != 5 or not b.isdigit(): continue
                try: a = round(float(r["excluUseAr"]), 2)
                except ValueError: continue
                lot = s + u + ("2" if (r.get("landCd") or "1").strip() == "2" else "1") + b.zfill(4) + (c if c.isdigit() else "0").zfill(4)
                T.setdefault(lot, collections.Counter())[a] += 1
    return [(l, c, True) for l, c in new.items()] + [(l, c, False) for l, c in old.items() if l not in new]

def plan(T, db):
    """할 일 → [(필지, 면적별 거래 수, 전에 받은 것)]. 값을 모르는 거래가 많은 필지부터, 최근 12개월에 거래가 없던 필지는 맨 뒤"""
    old = (dt.date.fromisoformat(TODAY) - dt.timedelta(days=AGAIN_DAYS)).isoformat(); out = []
    for l, need, new in T:
        v = db.get(l)
        if v is None or not v["u"] and v["at"] < old: out.append((new, sum(need.values()), l, need, None))
        elif v["u"] and new:
            d, some = v.get("d", 0), max(1, sum(need.values()) * .05)
            seen, good = {e for e, _, _ in v["u"]}, set() if not d and thin(v) else full([(e, c) for e, _, c in v["u"]])
            gone, part = sum(lack(need, seen).values()), sum(lack(need, good).values())       # 아직 안 나온 면적 · 공용면적을 모르는 면적의 거래 수
            if d < 3 and gone > some and v["p"] < -(-v["t"] // ROWS) or not d and part > some: out.append((new, part, l, need, v))
    return [x[2:] for x in sorted(out, key=lambda x: (not x[0], -x[1], x[2]))]

def load():
    db = {}
    for f in os.listdir(OUT) if os.path.isdir(OUT) else []:
        if re.fullmatch(r"\d{5}\.json", f):
            d = json.load(open(os.path.join(OUT, f), encoding="utf-8")); L = d["labels"]
            for lot, v in d["lots"].items(): db[lot] = {**v, "u": [[e, k, [(L[i], a) for i, a in c]] for e, k, c in v["u"]]}
    return db

def save(db, left):
    os.makedirs(OUT, exist_ok=True); gus = {}
    for lot, v in db.items(): gus.setdefault(lot[:5], {})[lot] = v
    dump = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":"))
    texts = {}
    for gu, lots in gus.items():
        cnt = collections.Counter(l for v in lots.values() for _, _, c in v["u"] for l, _ in c); L = [l for l, _ in sorted(cnt.items(), key=lambda x: (-x[1], x[0]))]; ix = {l: i for i, l in enumerate(L)}
        texts[gu + ".json"] = '{"labels":' + dump(L) + ',\n"lots":{\n' + ",\n".join(
            f'"{lot}":' + dump({**v, "u": [[e, k, [[ix[l], a] for l, a in c]] for e, k, c in v["u"]]}) for lot, v in sorted(lots.items())) + "\n}}\n"
    s = {"day": state["day"], "calls": min(state["calls"], DAILY), "lots": len(db), "found": sum(bool(v["u"]) for v in db.values()), "left": left, "why": state["why"], **({"limits": limits[-8:]} if limits else {}),
         "last": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "tally": {k: round(v) for k, v in tally.most_common()}}
    texts["_status.json"] = json.dumps(s, ensure_ascii=False, indent=1) + "\n"
    keys = [k for k in (RAW, KEY, urllib.parse.unquote(RAW)) if k]
    for f, t in texts.items():
        if any(k in t for k in keys): sys.exit("::error::결과에 인증키가 섞여 저장하지 않습니다.")
        with open(os.path.join(OUT, f), "w", encoding="utf-8", newline="\n") as fh: fh.write(t)
    return s

def main():
    if not RAW: sys.exit("::error::DATA_GO_KR_KEY 가 없습니다.")
    if os.path.exists(STATUS):
        s = json.load(open(STATUS, encoding="utf-8"))
        if s.get("day") == TODAY: state["calls"] = s.get("calls", 0)
    db, T = load(), targets(); todo = plan(T, db)
    print(f"거래 필지 {len(T):,} · 받은 필지 {len(db):,} · 할 일 {len(todo):,}(더 볼 필지 {sum(1 for t in todo if t[2]):,}) · 오늘 조회 {state['calls']:,}회", flush=True)
    done = miss = 0
    with ThreadPoolExecutor(THREADS) as ex:
        it, run = iter(todo), {}
        def more():
            while len(run) < THREADS * 2 and not state["why"]:
                t = next(it, None)
                if t is None: return
                run[ex.submit(lot_job, *t)] = t[0]
        more()
        while run:
            f = next(as_completed(run)); l = run.pop(f)
            try: db[l] = f.result(); done += 1
            except Stop: pass
            except Miss: miss += 1
            if done and done % 200 == 0: print(f"  {done:,}필지 · 조회 {state['calls']:,}회 · {dict(tally)}", flush=True)
            more()
    left = len(plan(T, db)); s = save(db, left)
    print(f"이번에 {done:,}필지(못 받음 {miss}) · 남음 {left:,} · 오늘 조회 {s['calls']:,}회 · 멈춘 까닭: {state['why'] or '없음'} · {s['tally']}")
    if state["why"].startswith("인증키"): sys.exit(f"::error::건축물대장 조회가 거부됐습니다: {state['why']}")
    sys.exit(3 if not left or state["why"] == "한도" else 0 if done else 4)

if __name__ == "__main__":
    main()
