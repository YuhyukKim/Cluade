# 일일 스캔 (2026-12-23)

주문은 내지 않는다. 아래 표는 검증을 통과한 1차 선별 규칙에 해당하는 종목이며 투자 권유가 아니다.

## 미국 — 기준일 2026-12-22

- 1차 선별 규칙: **가중 상대강도 상위 20%**
- 유니버스 2종목 중 후보 1종목 (오늘 새로 들어온 종목 1, 최근 5일 1)
- 후보 중 트렌드 템플릿 8조건 통과 0종목, 최근 5일 내 거래량 동반 60일 신고가 0종목
- 후보 중 변동성 하위 40%(승률 필터 통과) 0종목, 회피 경보(고변동성·과열 회전율·최근 급락) 1종목
- 유니버스에서 200일선 위에 있는 종목 비중 0%

| 종목 | 종가 | 시가총액(억 달러) | 52주 고가 대비 | RS 백분위 | 변동성 백분위 | 경보 | 템플릿 | 연속 통과일 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Graham Holdings Company (GHC) | 1,112.49 | 46 | 86% | 100 | 100 | 고변동성 | 5/8 | 1 |

전체 후보는 `latest_US.csv`. 정렬은 템플릿 통과 여부, 템플릿 점수, RS 백분위 순이다.

## 실행 중 문제

- 거시 가격 수집 실패: Command '['/opt/hostedtoolcache/Python/3.12.16/x64/bin/python', 'scripts/fetch_macro.py']' returned non-zero exit status
- 국면 판정 실패: data/macro_px.parquet
- 한국 자료 수집 실패: Command '['/opt/hostedtoolcache/Python/3.12.16/x64/bin/python', 'scripts/fetch_marcap.py', '2024']' returned non-zero ex
- 한국 스캔 실패: No objects to concatenate
