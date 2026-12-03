# 시장 국면 + 차트 시그널

> 이 저장소 루트에는 아파트 실거래 수집 파이프라인이 따로 있다. 이 프로젝트는 `market-signal/` 폴더 안에서만 동작한다.

한국(코스피·코스닥)과 미국 주식을 대상으로, 시장 국면을 판정하고 개별 종목 차트에서 매수·매도 신호를 찾는 시스템.
주문은 내지 않고 신호만 만든다. 보유 기간은 주 단위에서 길게는 6개월~1년을 전제로 한다.

## 현재 상태 (2026-11-22)

| 단계 | 상태 | 결과물 |
| --- | --- | --- |
| 1. 데이터 수집 | 완료. 한국은 FinanceData/marcap(KRX 원자료)로 교체 | `msl/marcap.py`, `reports/marcap_check.json` |
| 2. 이벤트형 신호 검증 (돌파·눌림목 등) | 완료 | `reports/validation_summary.md` |
| 3. 연속형 팩터 검증 (alphalens-reloaded) | 완료 | `reports/research_summary.md` 2장 |
| 4. 스캐너 규칙 검증 + 일일 스캐너 | 완료. GitHub Actions로 매일 실행 | `reports/scan/latest.md` |
| 5. 다중검정·과최적화 보정 (ml4t-diagnostic) | 완료 | `reports/research_summary.md` 4장 |
| 6. 국면 판정 (jumpmodels) | 위험 국면 완료. 성장 × 물가는 거시지표(FRED·ECOS) 필요 | `reports/research_summary.md` 5장 |
| 7. 매수·매도 규칙의 거래 단위 검증, 승률 진단 | 완료. 승률 필터·회피 경보를 스캐너에 반영 | `msl/trades.py`, `reports/research_summary.md` 6장 |
| 8. 외국인 수급의 시장 영향 (시장 수준) | 완료. 종목 수준은 자료 수집 중 | `msl/flows.py`, `reports/flows_market.json` |
| 9. 차트·알림·신호 기록 | 미착수 | |

## 지금까지의 결론

- **한국**: 보조지표 기반 돌파·눌림목·골든크로스 신호와 모멘텀·상대강도 상위 종목은 초과수익이 없거나 음(−)이다.
  유일하게 남은 것은 **52주 고가 근접도 상위 20%**(120일 초과수익 +2.6%, t 4.0)이고, 다중검정 보정 뒤에도 대부분의 검정을 통과한다.
- **미국**: **상대강도·6개월 모멘텀·200일선 이격도 상위 20%**가 120일 +2.5~2.7%(t 3.1~3.4)다. 다만 현재 상장 종목만 쓴 자료라 생존편향이 있다.
- 미너비니 트렌드 템플릿 8조건만으로는 두 시장 모두 유의하지 않다. 스캐너에서는 참고 열로만 붙인다.
- 점프 모형은 국면 전환 횟수를 줄이지만(연 20회 → 3~5회), 약세 판정 뒤 지수 수익률이 낮지 않아 매매 시점 신호로는 쓸 수 없다.
  한국에서 약세 국면의 돌파 신호 성과가 뚜렷이 나쁘다는 점은 필터 후보로 남긴다.

- **승률**: 한국 유니버스의 120일 승률 기저율은 약 40%다. 신규 편입 매수·이탈 매도·손절 규칙은 승률을 올리지 못했다(손절은 승률을 낮추고 손실 크기만 줄인다).
  승률을 가르는 것은 종목 특성이다. 고변동성·과열 회전율·소형·최근 급락 종목은 승률이 26~33%, 변동성 하위 20%는 47%다.
  스캐너는 한국 후보를 '변동성 하위 40%' 우선으로 정렬하고 회피 경보를 표시한다.

## 구조

```
msl/
  config.py      유니버스 하한, 지표 파라미터, 검증 구간
  marcap.py      marcap 원자료 -> 수정주가·수정거래량 복원, 시점별 거래대금·시가총액
  data.py        일봉 로딩, 유니버스 구성
  indicators.py  이동평균, RSI, MACD, 볼린저, 스토캐스틱, ATR, OBV, 매물대
  signals.py     이벤트형 매수·매도 신호 정의 (t일 종가까지의 데이터만 사용)
  validate.py    이벤트 스터디 (같은 날 유니버스 대비 초과수익, 표본 내·외)
  factors.py     연속형 팩터 검증 (alphalens-reloaded: 분위 수익률, IC)
  screen.py      스캐너 규칙(트렌드 템플릿 8조건 + 상대강도 + 거래량 돌파) 검증과 일일 스캔
  overfit.py     다중검정·과최적화 보정 (ml4t-diagnostic: DSR, Reality Check, FDR, PBO)
  regime.py      국면 판정 (jumpmodels: 워크포워드 + 온라인 추론)
  trades.py      매수·매도 규칙의 거래 단위 검증(승률·손익비), 특성별 승률 진단
  flows.py       외국인 수급과 지수의 동시·선행 관계 (KIS 시장별 투자자매매동향, data/kis/ 에 CSV 필요)
scripts/
  fetch_marcap.py        한국 원자료 수집 (FinanceData/marcap)
  fetch_us.py            미국 유니버스·일봉 수집 (Yahoo Finance)
  fetch_macro.py         국면 판정용 지수·금리·원자재 가격 수집 (Yahoo Finance)
  daily_scan.py          일일 스캔 (수집 -> 국면 -> 후보 표). Actions에서 실행
  make_report.py         검증 결과 요약 생성
  check_marcap.py        marcap 복원 수정주가를 네이버 수정주가와 대조
  fetch_kr.py, fetch_kr_splits.py   네이버 수정주가·분할 이벤트 수집 (대조용)
  ta_backtest_single.py  단일 종목 백테스트 (SK하이닉스·삼성전자 초기 검증용)
reports/                 검증 결과 (CSV, 요약 Markdown), scan/ 에 일일 스캔 결과
data/                    수집한 원자료 (저장소에 올리지 않음)
```

참고한 외부 자료: [FinanceData/marcap](https://github.com/FinanceData/marcap), [alphalens-reloaded](https://github.com/stefan-jansen/alphalens-reloaded),
[RyanJHamby/stock-screener](https://github.com/RyanJHamby/stock-screener)(스캐너 구조), [jumpmodels](https://github.com/Yizhan-Oliver-Shu/jump-models), ml4t-diagnostic.

## 실행

```bash
cd market-signal          # 모든 명령은 이 폴더에서 실행
pip install -r requirements.txt

# 일일 스캔만 (requirements-scan.txt로 충분)
python scripts/daily_scan.py

# 전체 검증 다시 돌리기
python scripts/fetch_marcap.py 2013 --build
python scripts/fetch_us.py && python scripts/fetch_macro.py
python -m msl.validate KR && python -m msl.validate US      # 이벤트형 신호
python -m msl.factors KR && python -m msl.factors US        # 연속형 팩터
python -m msl.screen validate KR && python -m msl.screen validate US
python -m msl.overfit KR && python -m msl.overfit US        # 위 세 결과를 모아 보정
python -m msl.regime                                        # 국면 (약 10분)
python -m msl.trades KR && python -m msl.trades KR hitmap   # 거래 단위 검증, 승률 진단 (US도 같음)
python scripts/make_report.py
```

## 일일 스캔 (GitHub Actions)

`.github/workflows/market-signal.yml`이 화~토 07:10(KST)에 `scripts/daily_scan.py`를 돌리고 결과를 `reports/scan/`에 커밋한다.
로그인이나 API 키는 쓰지 않는다. marcap 저장소의 갱신이 하루 이상 늦을 수 있어, 한국 기준일은 `latest.md`에 적힌 날짜로 확인한다.

## 유니버스 하한 (시점별 적용)

| 시장 | 시가총액 | 20일 평균 거래대금 |
| --- | --- | --- |
| 한국 | 1,000억 원 이상 | 30억 원 이상 |
| 미국 | 20억 달러 이상 | 2,000만 달러 이상 |

우선주와 스팩은 제외한다. 값은 `msl/config.py`에서 바꾼다.

## 데이터 한계

- 한국 가격은 네이버 수정주가다. 가격만 수정되고 거래량은 수정되지 않는다. Yahoo의 분할 이벤트는 비율·날짜가 부정확한 경우가 많아,
  비율이 4배 이상이고 실제 거래량 변화와 맞을 때만 소급 조정하고, 분할 뒤 20거래일은 거래량 조건 신호를 내지 않는다.
- 시점별 시가총액은 '수정종가 × 현재 상장주식수'로 근사했다. 증자가 많았던 종목은 과거 시가총액이 과대 추정된다.
- KRX 원자료(거래대금, 상장주식수, 투자자별 수급)는 KRX 계정 로그인이 필요하다. 연결되면 위 두 가지 근사를 대체한다.
- 미국은 현재 상장 종목만 받았다. 상장폐지 종목이 빠져 생존편향이 있다.
- 배당은 반영하지 않았다.
