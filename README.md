# Cluade — 제이든 리서치 아파트 단지분석 데이터

국토교통부 아파트 매매 실거래가(공공데이터포털 `getRTMSDataSvcAptTradeDev`)를 구(區)별·월별 CSV로 쌓는 저장소입니다. 아파트 단지분석 보고서(apt-report)가 이 CSV에서 단지명·전용면적으로 실거래를 골라 씁니다.

## 구조
- `requests.csv` — 과거 자료 요청 (구 코드 5자리, 시작월, 끝월, 메모, kind). 끝월을 비우면 이번 달까지 받습니다. 서울 25개 구의 최근 3개월은 여기 적지 않아도 늘 갱신되므로, 10년치 과거 자료나 서울 밖 지역이 필요할 때만 한 줄 추가합니다.
- `scripts/fetch_trades.py` — 월별로 API를 불러 `data/trades/<구코드>/<YYYYMM>.csv`로 저장합니다. 이미 받은 과거 달은 건너뛰고, 서울 25개 구의 매매·전월세 최근 3개월은 매번 다시 받습니다. 구·월별 수집 시각은 `data/_status.json`에 남습니다.
- `.github/workflows/apt-trades.yml` — 수동 실행, `requests.csv`·수집 스크립트 변경 시, 매주 월·목 06:40(KST)에 실행하고 바뀐 CSV를 커밋합니다.
- `scripts/fetch_supply.py` — 최근 12개월에 거래된 서울 필지의 건축물대장(전유공용면적, `getBrExposPubuseAreaInfo`)을 받아 `data/supply/<구코드>.json`에 가구별 공용면적을 용도별로 모읍니다. 실거래 자료에 없는 공급면적(전용 + 계단·복도·벽체)을 인서울아파트가 여기서 계산합니다. 파일 모양은 스크립트 첫머리에 있습니다.
- `.github/workflows/apt-supply.yml` — 매일 00:20(KST)과 수집 스크립트 변경 시, 수동으로 실행합니다. 하루 1만 회 한도 안에서 거래가 많은 필지부터 받고, 다 받은 뒤에는 새로 거래된 필지만 받습니다. 진행 상황은 `data/supply/_status.json`에 남습니다.

## 처음 한 번 설정
1. data.go.kr에서 「국토교통부_아파트 매매 실거래가 상세 자료」와 「국토교통부_건축HUB_건축물대장정보 서비스」 활용신청 → 일반 인증키 복사
2. 이 저장소 Settings → Secrets and variables → Actions → New repository secret
   - Name: `DATA_GO_KR_KEY`, Secret: 인증키(Encoding·Decoding 모두 가능)
3. Actions 탭 → apt-trades → Run workflow

## 주의
- 금액(`dealAmount`)은 만원, 쉼표 포함 문자열 그대로 저장합니다.
- `cdealType`이 'O'인 행은 해제된 거래입니다. 분석할 때 빼야 합니다.
- 최근 1~2개월은 신고가 덜 들어와 건수가 적게 잡힐 수 있습니다.
