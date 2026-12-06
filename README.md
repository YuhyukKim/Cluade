# Cluade — 제이든 리서치 아파트 단지분석 데이터

국토교통부 아파트 매매 실거래가(공공데이터포털 `getRTMSDataSvcAptTradeDev`)를 구(區)별·월별 CSV로 쌓는 저장소입니다. 아파트 단지분석 보고서(apt-report)가 이 CSV에서 단지명·전용면적으로 실거래를 골라 씁니다.

## 구조
- `requests.csv` — 받을 지역과 기간 (구 코드 5자리, 시작월, 끝월). 단지분석을 새로 할 때 그 단지의 구가 없으면 한 줄 추가합니다.
- `scripts/fetch_trades.py` — 월별로 API를 불러 `data/trades/<구코드>/<YYYYMM>.csv`로 저장합니다. 이미 받은 달은 건너뛰고, 최근 3개월은 신고 지연 때문에 매번 다시 받습니다.
- `.github/workflows/apt-trades.yml` — 수동 실행, `requests.csv` 변경 시, 매월 20일 06:40(KST)에 실행하고 바뀐 CSV를 커밋합니다.

## 처음 한 번 설정
1. data.go.kr에서 「국토교통부_아파트 매매 실거래가 상세 자료」 활용신청 → 일반 인증키 복사
2. 이 저장소 Settings → Secrets and variables → Actions → New repository secret
   - Name: `DATA_GO_KR_KEY`, Secret: 인증키(Encoding·Decoding 모두 가능)
3. Actions 탭 → apt-trades → Run workflow

## 주의
- 금액(`dealAmount`)은 만원, 쉼표 포함 문자열 그대로 저장합니다.
- `cdealType`이 'O'인 행은 해제된 거래입니다. 분석할 때 빼야 합니다.
- 최근 1~2개월은 신고가 덜 들어와 건수가 적게 잡힐 수 있습니다.

## 인서울부동산 (서울 25개 구 실거래 지도)
- `inseoul/template.html` — 페이지 원본. `scripts/inseoul_build.py`가 실거래 CSV로 구별 지표(전용 평당가·1년/3개월 변동·거래량)와 단지별 거래를 계산해 `inseoul/site/`에 완성본을 만듭니다.
- `inseoul/site/` — 배포할 정적 사이트. Cloudflare Pages에서 이 저장소를 연결하고 빌드 명령 없이 출력 폴더를 `inseoul/site`로 지정하면 됩니다.
- `.github/workflows/inseoul.yml` — apt-trades가 끝나면 자동 실행됩니다.
- 단지 지도 좌표: Secrets에 `VWORLD_API_KEY`(브이월드 인증키), Variables에 `VWORLD_DOMAIN`(발급 때 넣은 서비스 URL)을 등록하면 지번 주소를 좌표로 바꿔 `data/inseoul/geocode.json`에 캐시합니다. 키가 없으면 지도 대신 목록으로 나옵니다.
