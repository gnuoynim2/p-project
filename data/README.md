# 갈래말래 - 농산물 데이터 자동화 파이프라인

## 1. 구현 목적

농산물 가격 예측 서비스에 필요한 가격, 기상, 도매시장 거래량 데이터를 자동으로 수집하고 전처리하여 PostgreSQL 데이터베이스에 적재한다.

기존 데이터를 유지하면서 새롭게 공개되는 데이터를 수집하고, 과거 데이터의 수정 사항도 반영하도록 구성하였다. 수집부터 데이터베이스 적재까지 하나의 파이프라인으로 연결하여 별도의 수동 작업 없이 데이터를 갱신할 수 있도록 구현하였다.

## 2. 전체 시스템 구조

```text
공공데이터 API
    |
    +-- KAMIS   : 농산물 가격
    +-- ASOS    : 기상 관측
    +-- KATSALE : 도매시장 거래량
    |
    v
원본 CSV 데이터 저장 및 갱신
    |
    v
데이터 전처리
    |
    +-- 학습용 데이터셋 생성 --> AI 가격 예측 모델
    |
    v
데이터 검증 및 PostgreSQL 적재
    |
    v
Backend API --> Frontend
```

AI 모델의 학습 및 예측 결과 적재는 현재 데이터 자동화 파이프라인의 실행 범위에 포함하지 않는다.

## 3. 자동 수집 대상

| 데이터 | 제공 기관 | 갱신 단위 | 실행 파일 |
|---|---|---|---|
| KAMIS 가격 | 한국농수산식품유통공사 | 일별 | update_kamis.py |
| ASOS 기상 관측 | 기상청 | 일별 | update_asos.py |
| KATSALE 도매시장 거래 | 한국농수산식품유통공사 | 일별 | update_katsale.py |

KAMIS 원본은 농축수산물 데이터를 유지하며 전처리 및 가격 데이터 적재 과정에서 농산물만 선별한다.

대상 농산물 부류는 식량작물, 채소류, 특용작물, 과일류이다.

KATSALE은 현재 가락시장(110001) 거래 데이터를 사용하며, ASOS는 전국 30개 관측소의 일별 기상 데이터를 사용한다.

WIPAN 수산물 위판 수집 코드와 기존 데이터는 유지하되 정기 자동 수집 대상에서는 제외하였다. 도축실적, 사료, 가축질병, 수온 및 해양 관측 데이터도 기존 자료를 보존한다.

## 4. 디렉터리 구조

```text
p-project/
├── backend/
│   └── V2__init_schema.sql
├── data/
│   ├── raw/
│   │   ├── kamis/
│   │   ├── asos/
│   │   ├── katsale/
│   │   ├── wipan/
│   │   └── 기타 기존 데이터/
│   ├── processed/
│   │   ├── daily/
│   │   │   └── train_daily.csv
│   │   └── item_map_used.csv
│   ├── preprocessing/
│   │   ├── build_dataset.py
│   │   └── data/
│   ├── backups/
│   ├── logs/
│   ├── state/
│   ├── tests/
│   │   └── test_sync_guard.py
│   ├── update_kamis.py
│   ├── update_asos.py
│   ├── update_katsale.py
│   ├── update_wipan.py
│   ├── run_all.py
│   ├── run_preprocessing.py
│   ├── db_config.py
│   ├── load_items.py
│   ├── load_market_map.py
│   ├── load_prices.py
│   ├── load_asos.py
│   ├── load_trade_items.py
│   ├── load_trade_origin.py
│   ├── load_all.py
│   ├── sync_guard.py
│   ├── cleanup_backups.py
│   ├── log_config.py
│   ├── run_pipeline.py
│   ├── run_job.sh
│   ├── crontab.txt
│   ├── requirements.txt
│   ├── .env.example
│   └── .gitignore
└── frontend/
```

원본 데이터, 전처리 결과, 백업 및 로그 디렉터리는 실행 환경에서 관리하며 GitHub에 업로드하지 않는다.

## 5. 실행 환경

- OS: Ubuntu / WSL
- Python: 3.12
- 가상환경: Conda
- Database: PostgreSQL 16
- DB 실행 환경: Docker
- 자동 실행: Cron
- 운영 예정 환경: AWS EC2

### 5.1 Python 환경 설정

프로젝트 루트에서 실행한다.

```bash
conda create -n p-project python=3.12 -y
conda activate p-project
pip install -r data/requirements.txt
```

### 5.2 환경변수 설정

최초 실행 시 환경변수 파일을 생성한다.

```bash
cp -n data/.env.example data/.env
```

`data/.env`에 발급받은 API 인증 정보와 PostgreSQL 접속 정보를 입력한다.

```env
KAMIS_CERT_KEY=
KAMIS_CERT_ID=
DATA_GO_KR_KEY=

DB_HOST=127.0.0.1
DB_PORT=5432
DB_NAME=gallae
DB_USER=gallae
DB_PASSWORD=
```

실제 인증키와 비밀번호는 GitHub에 업로드하지 않는다.

### 5.3 기존 데이터 배치

자동 갱신을 실행하기 전에 다음 원본 CSV가 필요하다.

| 데이터 | 파일 경로 |
|---|---|
| KAMIS 가격 | data/raw/kamis/kamis_bydate.csv |
| ASOS 기상 | data/raw/asos/asos_daily.csv |
| KATSALE 품목 | data/raw/katsale/katsale_items.csv |
| KATSALE 산지 | data/raw/katsale/katsale_origin.csv |

기존 수집 데이터는 별도로 전달받아 지정된 경로에 배치한다. GitHub에서 소스 코드만 내려받은 상태로는 전체 파이프라인을 실행할 수 없다.

## 6. PostgreSQL 설정

PostgreSQL 16 데이터베이스를 준비하고 환경변수에 지정한 접속 정보와 일치하도록 설정한다.

신규 로컬 데이터베이스에는 통합된 V2 스키마만 적용한다.

기존 데이터베이스에는 이미 적용된 SQL을 중복 실행하지 않도록 주의한다. 팀에서 Flyway를 사용하는 경우 해당 마이그레이션 관리 방식에 따라 적용한다.

통합 V2 스키마는 품목별 거래량과 산지별 거래량의 데이터 집계 단위 차이를 반영하며, 총 13개 테이블로 구성된다.

공용 데이터베이스에 적용하기 전 팀원과 스키마 변경 사항을 협의한다.

## 7. 데이터 수집 자동화

`run_all.py`에서 KAMIS, ASOS, KATSALE 수집기를 순차적으로 실행한다.

기존 데이터의 마지막 날짜를 기준으로 최근 기간을 재수집하여 신규 데이터와 기존 데이터의 수정 사항을 반영한다.

주요 처리 방식은 다음과 같다.

- API 응답 및 데이터 구조 검증
- 기존 데이터와 신규 데이터 병합
- 식별 키를 기준으로 중복 제거
- 기존 데이터 백업
- 임시 파일을 이용한 CSV 갱신
- 실행 결과 및 오류 기록

KAMIS는 요청 날짜(req_date)와 실제 관측 날짜(date)가 다를 수 있으므로 실제 관측 날짜를 기준으로 데이터를 관리한다.

## 8. 데이터 전처리 자동화

`run_preprocessing.py`에서 기존 `build_dataset.py`를 실행한다.

기존 전처리 코드의 계산 방식은 수정하지 않으며, 필요한 원본 데이터는 심볼릭 링크를 이용하여 연결한다.

전처리 완료 후 농산물 부류만 선별하고 다음 파일을 갱신한다.

- `data/processed/daily/train_daily.csv`
- `data/processed/item_map_used.csv`

전처리 과정에서는 필수 컬럼, 결측값, 가격 유효성, 시계열 식별자, 날짜 및 중복 데이터를 검증한다.

기존 데이터의 식별 키가 누락된 경우 갱신을 중단하며, 기존 전처리 결과는 백업 후 교체한다.

## 9. PostgreSQL 자동 적재

`load_all.py`에서 다음 적재기를 순차적으로 실행한다.

| 순서 | 실행 파일 | 대상 테이블 |
|---|---|---|
| 1 | load_items.py | item |
| 2 | load_market_map.py | item_market_map |
| 3 | load_prices.py | price_daily |
| 4 | load_asos.py | weather_daily |
| 5 | load_trade_items.py | trade_item_daily |
| 6 | load_trade_origin.py | trade_origin_daily |

`weather_station`은 초기 스키마에 등록된 관측소 정보를 사용한다.

데이터 적재 시 PostgreSQL 임시 테이블과 COPY를 이용하며, UPSERT 방식으로 신규 데이터를 삽입하고 변경된 기존 데이터만 갱신한다.

품목 식별자와 기존 데이터의 기본키를 유지하여 반복 실행 시 불필요한 중복 삽입을 방지한다.

## 10. 거래량 테이블 분리

기존 `trade_volume` 테이블은 품목과 산지의 결합 정보를 저장하도록 설계되어 있었다.

그러나 KATSALE 품목 데이터와 산지 데이터의 집계 단위가 서로 달라 정확한 품종별 산지 거래량을 직접 구성할 수 없다.

이를 해결하기 위해 통합 V2에서 다음 두 테이블을 사용한다.

| 테이블 | 집계 단위 |
|---|---|
| trade_item_daily | 품목 시계열 및 날짜 |
| trade_origin_daily | 시장 중분류, 날짜 및 산지 |

기존 `trade_volume` 테이블은 미사용 및 데이터 0행을 확인한 후 제거하였다. 기존 적재 데이터는 그대로 유지하였다.

동일한 시장 품목에 여러 가격 시계열이 매핑될 수 있으므로 품목별 거래량을 단순 합산하여 시장 전체 거래량으로 사용하지 않는다.

원본에 포함된 음수 거래량과 거래금액은 임의로 제거하지 않고 보존한다.

## 11. 데이터 보호 및 중복 실행 방지

`run_job.sh`에서 flock을 이용하여 공통 실행 잠금을 관리한다.

전체 파이프라인과 개별 작업이 동시에 실행되지 않도록 구성하였다.

`sync_guard.py`는 기존 DB 데이터와 신규 적재 대상의 식별 키를 비교한다.

검사 대상은 다음과 같다.

- item_market_map
- price_daily
- weather_daily
- trade_item_daily
- trade_origin_daily

기존 데이터가 누락되거나 임시 테이블이 비어 있는 경우 적재를 중단한다. 기존 데이터는 자동 삭제하지 않으며 수동 검토를 진행한다.

전체 파이프라인이 하나의 DB 트랜잭션으로 구성된 것은 아니므로 이후 단계에서 실패하더라도 이전에 성공한 적재 작업까지 일괄 롤백되지는 않는다.

## 12. 실행 방법

모든 명령은 프로젝트 루트에서 실행한다.

### 12.1 환경 검사

```bash
./data/run_job.sh pipeline --check
```

필수 파일 및 PostgreSQL 연결 상태를 확인한다.

### 12.2 수집 테스트

```bash
./data/run_job.sh collect --dry-run
```

현재 정기 수집 대상의 데이터 상태와 예정 API 호출 수를 확인한다. 실제 API 수집 및 CSV 갱신은 수행하지 않는다.

### 12.3 전체 파이프라인 실행

```bash
./data/run_job.sh pipeline
```

API 수집, 데이터 전처리, PostgreSQL 적재를 순차적으로 실행한다.

### 12.4 수집을 제외한 실행

```bash
./data/run_job.sh pipeline --skip-collect
```

기존 원본 데이터를 이용하여 전처리 및 DB 적재만 수행한다.

### 12.5 개별 단계 실행

```bash
./data/run_job.sh collect
./data/run_job.sh preprocess
./data/run_job.sh load
```

공통 잠금이 적용되도록 일반적인 운영에서는 Python 파일을 직접 실행하기보다 `run_job.sh`를 사용한다.

### 12.6 Python 경로 직접 지정

```bash
P_PROJECT_PYTHON="$(which python)" ./data/run_job.sh pipeline --check
```

다른 Conda 환경이나 Python 가상환경을 사용할 경우 실행 경로를 직접 지정할 수 있다.

## 13. 백업 및 로그 관리

백업은 `data/backups/`에 저장한다.

보관 정책은 다음과 같다.

- 최근 7일간 생성된 백업 보관
- 현재 월을 포함한 최근 3개월의 월별 최신 백업 보관
- 데이터별 가장 최근 백업은 항상 보관
- 나머지 오래된 백업은 자동 삭제

원본 CSV 및 전처리 결과에 적용하며 수동 코드 백업은 자동 정리 대상에서 제외한다.

백업 삭제 대상 확인:

```bash
flock -n data/state/automation.lock \
  python data/cleanup_backups.py --dry-run
```

주요 로그는 `data/logs/`에서 확인할 수 있다.

| 로그 파일 | 내용 |
|---|---|
| kamis.log | 가격 수집 |
| asos.log | 기상 수집 |
| katsale.log | 도매시장 거래 수집 |
| run_all.log | 통합 수집 |
| cleanup.log | 백업 정리 |
| pipeline.log | 전체 파이프라인 |
| cron.log | 예약 실행 출력 |

```bash
tail -n 100 data/logs/pipeline.log
```

수집 및 파이프라인의 회전 로그는 이전 로그 파일을 최대 30개까지 보관한다. Cron 출력 로그는 별도 용량 관리가 필요하다.

CSV 백업과 PostgreSQL 데이터베이스 자체의 백업은 별도로 관리해야 한다.

## 14. Cron 자동 실행

매일 오후 2시(KST)에 전체 파이프라인을 실행하도록 설정하였다.

```cron
0 14 * * * /bin/bash /home/user/p-project/data/run_job.sh pipeline >> /home/user/p-project/data/logs/cron.log 2>&1
```

`data/crontab.txt`에 설정을 보관한다.

다른 환경에서는 프로젝트 경로와 Python 경로, 시스템 시간대를 확인한 후 기존 Cron 작업을 유지하면서 필요한 항목을 등록한다.

```bash
crontab -e
crontab -l
```

WSL이 종료되어 있으면 예약된 작업이 실행되지 않는다.

## 15. 테스트 결과

2026년 12월 5일 로컬 환경 기준이다.

| 테스트 항목 | 결과 |
|---|---|
| 실제 API 데이터 수집 | 3/3 성공 |
| 전처리 원본 코드 무결성 검사 | 성공 |
| 농산물 전처리 | 성공 |
| DB 통합 적재 | 6/6 성공 |
| 반복 적재 중복 방지 | 성공 |
| 공통 실행 잠금 | 성공 |
| 데이터 누락 감지 테스트 | 5/5 성공 |
| 백업 정리 Dry-run | 성공 |
| 전체 파이프라인 | 3/3 성공 |
| Cron 예약 환경 검사 | 성공 |
| Python 실행 경로 테스트 | 3/3 성공 |

전체 파이프라인 실행 시간은 약 7분 54초이다.

### 데이터베이스 적재 현황

| 테이블 | 데이터 수 | 최신 날짜 |
|---|---:|---|
| item | 110 | - |
| item_market_map | 93 | - |
| price_daily | 181,853 | 2026-12-03 |
| weather_station | 30 | - |
| weather_daily | 227,373 | 2026-12-04 |
| trade_item_daily | 201,779 | 2026-12-04 |
| trade_origin_daily | 696,055 | 2026-12-04 |
| 합계 | 1,307,293 | - |

농산물 70개 품목과 110개 가격 시계열을 관리한다.

가격 데이터의 최신 날짜는 API에서 반환된 실제 관측 날짜를 기준으로 한다.

## 16. GitHub 관리

다음 항목은 GitHub에 업로드하지 않는다.

- 실제 환경변수 파일(.env)
- 원본 CSV 데이터(raw/)
- 전처리 결과(processed/)
- 전처리 입력 데이터(preprocessing/data/)
- 백업(backups/)
- 로그(logs/)
- 실행 상태(state/)
- Python 캐시 파일

GitHub에는 데이터 자동화 소스 코드, DB 스키마, 테스트 코드, 환경 설정 예시 및 실행 문서를 업로드한다.

## 17. 향후 작업 및 운영 시 고려사항

- AWS EC2 운영 환경 배포
- 공용 데이터베이스 스키마 협의 및 적용
- 기존 데이터와 환경변수의 서버 이전
- AI 가격 예측 결과 적재 방식 협의
- Backend 및 Frontend 연동 검증
- Cron을 통한 실제 전체 파이프라인 실행 확인
- PostgreSQL 자체 백업 및 복구 정책 마련
- 오래된 백업의 실제 삭제 검증
- Cron 출력 로그 용량 관리

현재 로컬 환경에서 데이터 수집부터 전처리, PostgreSQL 적재까지 전체 파이프라인의 실제 실행을 완료하였다.
