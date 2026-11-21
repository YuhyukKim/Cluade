"""FinanceData/marcap(KRX 일별 시세·시가총액·거래대금) 내려받기.
출처: https://github.com/FinanceData/marcap  (data/marcap-YYYY.parquet, 수정주가 아님)
실행: python scripts/fetch_marcap.py [시작연도, 기본 2013] [--build]
  --build : 받은 뒤 종목별 수정주가 파일(data/kr_mc/)까지 만든다(검증용). 스캐너만 돌릴 때는 필요 없다.
이미 받은 과거 연도 파일은 건너뛰고, 올해와 작년 파일은 항상 다시 받는다.
"""
import datetime as dt
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.environ.get("MSL_DATA", "data")
URL = "https://raw.githubusercontent.com/FinanceData/marcap/master/data/marcap-{y}.parquet"

args = [a for a in sys.argv[1:] if not a.startswith("--")]
start = int(args[0]) if args else 2013
this = dt.date.today().year
os.makedirs(f"{DATA}/marcap", exist_ok=True)
for y in range(start, this + 1):
    path = f"{DATA}/marcap/marcap-{y}.parquet"
    if os.path.exists(path) and y < this - 1:
        continue
    for attempt in range(4):
        try:
            tmp = path + ".part"
            urllib.request.urlretrieve(URL.format(y=y), tmp)
            import pandas as pd
            n = len(pd.read_parquet(tmp, columns=["Code"]))          # 깨진 파일이면 여기서 예외
            os.replace(tmp, path)
            print(y, f"{n:,}행", flush=True)
            break
        except Exception as e:
            print(y, "재시도", attempt + 1, str(e)[:80], flush=True)
            time.sleep(5 * (attempt + 1))
    else:
        raise SystemExit(f"{y}년 파일을 받지 못했다")

if "--build" in sys.argv:
    from msl.marcap import build
    u, e = build()
    print(f"종목 {len(u):,}개 (거래 종료 {int(u.delisted.sum()):,}개), 권리 이벤트 {len(e):,}건")
