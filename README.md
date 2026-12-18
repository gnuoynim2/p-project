# 갈래말래 — AI 기반 농산물 가격 예측

농산물 도매가격이 **앞으로 1일~28일 동안 어떻게 움직일지** 예측해서, 예상가와 80% 예측 범위, 그렇게 예측한 근거를 함께 보여 주는 웹 서비스입니다.
식당·학교 급식소·무료급식소처럼 농산물을 한 번에 많이 사는 곳이 "지금 살지, 며칠 기다릴지"를 정하는 데 도움을 주려고 만들었습니다.

- 서비스 주소: https://gallaemallae.duckdns.org
- 가천대학교 컴퓨터공학과 P-실무프로젝트 (2026년 2학기) · 팀 갈래말래

<p align="center">
  <img src="docs/images/screen_forecast.png" width="49%" alt="농산물 예측 화면">
  <img src="docs/images/screen_market_map.png" width="49%" alt="도매 시세 지도">
</p>

## 주요 기능

| 기능 | 설명 |
| --- | --- |
| 도매 시세 지도 | 채소·과일·식량·특용작물별로 품목을 타일로 보여 주고, 직전 관측일보다 오른 품목은 빨간색, 내린 품목은 파란색으로 표시 |
| 가격 예측 | 113개 품목·품종의 kg당 도매가를 1~7일, 14·21·28일 뒤까지 예측. 최근 30일 실제 가격 뒤에 예측선과 80% 범위(노란 띠)를 이어서 표시 |
| 날짜별 예상가 | 내일부터 7일 뒤까지 날짜 카드를 눌러 그날 예상가와 등락률 확인 (일별·주별 전환) |
| 예측 근거 | 고른 날짜의 예측에 영향을 준 요인을 최대 3개, 올림·내림과 기여도(%p)로 표시 |
| 검색·즐겨찾기·장바구니 | 이름·별칭·초성 검색, 로그인하면 계정에 저장 (로그인 없이도 브라우저에 저장) |

<p align="center"><img src="docs/images/forecast_reasons.png" width="70%" alt="예측 근거 표시"></p>

## 시스템 구조

<p align="center"><img src="docs/images/architecture.png" width="90%" alt="시스템 구조"></p>

1. **수집·전처리**: 서버(AWS EC2)에서 매일 14시에 KAMIS 가격, 가락시장 정산정보, 기상청 ASOS 날씨를 받아 정리합니다.
2. **DB**: 가격·날씨·예측·예측 근거를 PostgreSQL(AWS RDS)에 저장합니다.
3. **AI 예측**: 저장된 LightGBM 모델 50개로 113개 품목 × 10개 기간을 예측하고, SHAP으로 근거를 계산해 DB에 넣습니다.
4. **백엔드**: Spring Boot가 날짜별 예측과 근거를 `/api/dashboard`로 내려 줍니다.
5. **웹 화면**: React(Vite)로 만든 화면을 nginx가 HTTPS로 제공합니다.

## 기술 스택

| 구분 | 사용 기술 |
| --- | --- |
| 프론트엔드 | React, Vite |
| 백엔드 | Spring Boot, Java 17 |
| 데이터베이스 | PostgreSQL (AWS RDS) |
| AI·데이터 | Python, pandas, LightGBM, SHAP(TreeSHAP), scikit-learn, PyTorch(비교 실험) |
| 배포·운영 | AWS EC2, nginx, systemd, cron, DuckDNS |

## AI 모델

- **예측 대상**: KAMIS 도매가(kg당)를 오늘 대비 등락률 `log(h일 뒤 가격 ÷ 오늘 가격)`로 바꿔 113개 품목을 한 모델로 학습
- **입력 변수 53개**: 최근 가격 흐름, 작년 같은 때 대비, 소매가, 가락시장 반입량·경락 단가, 산지 쏠림, 산지·전국 날씨, 계절·명절·김장철, 짝 품목 가격, 품목 구분
- **모델**: 예측 기간 10개 × (가운데 예상값 + 10·90%, 5·95% 분위) = LightGBM 50개
- **범위 보정**: 2024년 자료로 부류(채소·과일·식량·특용)별 CQR 보정 → 시험 기간에서 80% 범위에 실제 가격이 81~83% 들어옴
- **기간 나누기**: 학습 2016~2023 · 검증 2024 · 시험 2025.01~2026.11 (시간 순서로 나눔)
- **버전 관리**: version_1~8까지 한 번에 하나씩 바꿔 가며 2024 검증으로 채택 여부를 정함 (최종 version_8)

### 다른 모델과 비교 (시험 기간, MAPE %, 낮을수록 정확)

같은 학습 표·같은 기간·같은 채점으로, 모든 모델이 예측을 낸 같은 행(367,633행)만 비교했습니다.

| 모델 | 1일 | 3일 | 7일 | 14일 | 21일 | 28일 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 오늘 가격 그대로 | 1.84 | 3.68 | 6.32 | 9.93 | 12.65 | 15.00 |
| 작년 흐름 적용 | 2.78 | 5.34 | 8.91 | 13.12 | 15.55 | 16.92 |
| 선형 회귀 (Ridge) | 1.80 | 3.62 | 6.46 | 10.31 | 13.13 | 15.85 |
| ARIMA | 1.78 | 3.58 | 6.24 | 9.89 | 12.65 | 15.04 |
| LSTM | 1.80 | 3.56 | 6.06 | 9.25 | 11.42 | 13.16 |
| Transformer | 1.77 | 3.48 | 5.95 | 9.04 | 11.05 | 12.57 |
| **LightGBM version_8** | **1.73** | **3.35** | **5.76** | **8.48** | **10.13** | **11.43** |

- 오늘 가격 그대로 쓰는 방법보다 7일 뒤 오차 8.9%, 28일 뒤 오차 23.8% 감소
- 가격이 3% 이상 움직인 날의 방향 적중: 1일 72.3% · 7일 70.0% · 14일 72.6% · 28일 77.0%

<p align="center"><img src="docs/images/model_compare.png" width="80%" alt="모델별 오차 비교"></p>

## 데이터 출처

| 자료 | 내용 | 기간 |
| --- | --- | --- |
| KAMIS 농산물유통정보 Open API | 품목·품종별 일별 도매가·소매가 | 2016~ |
| aT 도매시장 통합정보(KATSALE) | 서울 가락시장 품목별 반입량, 경락 단가, 산지별 출하 | 2018~ |
| 기상청 ASOS | 관측소 30곳 일별 기온·강수·일조 등 | 2016~ |

## 폴더 구조

```
p-project/
├── frontend-v2/     웹 화면 (React + Vite) — 시세 지도, 예측, 검색, 즐겨찾기, 장바구니, 로그인
├── backend/         API 서버 (Spring Boot) — 대시보드·회원·사용자 목록 API
├── data/            데이터 수집·전처리, AI 학습·예측, DB 적재, 자동 실행 스크립트
│   ├── collect_*.py, preprocess.py, build_dataset.py   수집·정리·학습 표 만들기
│   ├── train_model.py                                   모델 학습 (version_1~8 설정)
│   ├── compare_models.py, compare_deep.py, ensemble.py  다른 모델과 비교
│   ├── predict_today.py                                 매일 예측 + SHAP 근거
│   ├── load_live_predictions.py, fill_actual_prices.py  예측·근거 DB 적재, 실제가 채우기
│   ├── results_wholesale_version_*/                     버전별 학습 결과(성적, 예측, 모델)
│   └── model_package_version_8/                         서비스에 쓰는 최종 모델
├── frontend/        초기 화면 (frontend-v2로 대체)
└── docs/images/     README 그림
```

## 실행 방법

API 키와 DB 접속 정보는 저장소에 없습니다. 각자 `.env`나 환경 변수로 넣어 실행합니다.

**AI·데이터** (Python 3.10 이상)
```bash
cd data
pip install -r requirements.txt
cp .env.example .env              # KAMIS_CERT_KEY, KAMIS_CERT_ID 입력
python train_model.py             # 학습 (결과: results_wholesale_version_8/)
python predict_today.py --date 2026-12-01 --out live_sim   # 특정 날짜 기준 예측 시험
```

**백엔드** (Java 17)
```bash
cd backend
export SPRING_DATASOURCE_URL=jdbc:postgresql://<호스트>:5432/<DB>
export SPRING_DATASOURCE_USERNAME=<사용자>
export SPRING_DATASOURCE_PASSWORD=<비밀번호>
./gradlew bootRun                 # http://localhost:8080
```

**프론트엔드** (Node 20 이상)
```bash
cd frontend-v2
npm ci
npm run dev                       # API 없이 예시 품목으로 실행
VITE_DASHBOARD_URL=/api/dashboard VITE_API_URL=. npm run build   # 배포용 빌드
```

자세한 내용은 [backend/README.md](backend/README.md), [frontend-v2/README.md](frontend-v2/README.md)를 참고하세요.

## 팀 갈래말래

| 이름 | 역할 |
| --- | --- |
| 이민영 (팀장) | AI 모델 설계·학습(version_1~8), 모델 비교, SHAP 예측 근거, 매일 예측 자동화, 배포 |
| 김지원 | DB 구축, 데이터 수집·적재 자동화, 예측·근거 DB 연동 |
| 박기덕 | 백엔드 API (날짜별 예측·근거, 회원·즐겨찾기·장바구니) |
| 김은우 | 프론트엔드 — 시각화 및 반응형 UI/UX |
| 정재민 | 프론트엔드 — 시각화 및 반응형 UI/UX |

## 한계와 향후 계획

- 학습 기간에 드문 급등락은 잘 맞히지 못하고, 멀리 볼수록 오차와 범위가 커집니다 (28일 뒤 평균 오차 11.43%).
- 반입량·경락 단가는 서울 가락시장 한 곳의 자료만 씁니다.
- 실제 구매비를 얼마나 줄이는지는 아직 측정하지 않았습니다.
- 다음 단계: 지방 도매시장·재배면적·수입량 등 자료 확장, 여러 해에 걸친 롤링 검증, 급식소 실제 발주 기록으로 효과 확인

## 사용한 공공데이터

이 서비스는 한국농수산식품유통공사(KAMIS, KATSALE)와 기상청(ASOS)의 공공데이터를 사용합니다.
