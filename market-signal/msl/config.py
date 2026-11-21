"""공통 설정: 유니버스 하한, 지표 파라미터, 검증 구간."""

# 유니버스 하한 (시점별 적용)
KR = dict(
    name="KR",
    min_mcap=1e11,          # 시가총액 1,000억 원
    min_tv20=3e9,           # 20일 평균 거래대금 30억 원
    surge_ret=0.12,         # 교재 1단계: 하루 +12% 이상
    surge_tv=1e11,          # 교재 1단계: 거래대금 1,000억 원 이상
    surge_mcap=(1e11, 5e12),  # 교재 검색식: 시가총액 1,000억~5조 원
)
US = dict(
    name="US",
    min_mcap=2e9,           # 시가총액 20억 달러
    min_tv20=2e7,           # 20일 평균 거래대금 2,000만 달러
    surge_ret=None, surge_tv=None, surge_mcap=None,
)

# 지표·신호 파라미터 (통용 기본값, 최적화하지 않음)
P = dict(trend_ma=120, bo_look=60, bo_long=250, vr=1.5, overhead_max=0.20,
         rsi_pb=40, near=0.03, chand=3.0)

HORIZONS = (5, 20, 60, 120, 250)   # 신호 뒤 수익률 측정 구간(거래일)
DEDUPE = 10                         # 같은 종목·같은 신호는 10거래일 안에서 첫 번째만 센다
START = "2015-01-02"                # 지표 워밍업(240일) 이후
IS_END = "2020-12-30"               # 표본 내: 2015~2020, 표본 외: 2021~
