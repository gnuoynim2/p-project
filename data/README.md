# KAMIS 전 품목 일별 도·소매 가격 수집

## 준비
```
pip install -r requirements.txt
copy .env.example .env      # 메모장으로 열어 KAMIS_CERT_KEY, KAMIS_CERT_ID 입력
```
`.env`와 `data/`는 GitHub에 올라가지 않는다(`.gitignore`).

## 실행 순서
| 단계 | 명령 | 하는 일 | 호출 수 |
|---|---|---|---|
| 1 | `python collect_kamis.py codes` | 최근 1년 매달 15일을 부류·소매/도매별로 조회해 **품목·품종·등급 코드표** 생성 (`data/kamis_codes.csv`). 계절 품종(배추 봄·고랭지·가을·월동)까지 잡힘. 기본은 '상품' 등급만 | 최대 144회 |
| 2 | `python collect_kamis.py test` | 코드표 첫 줄로 **1년치가 한 번에 오는지** 시험 | 1회 |
| 3 | `python collect_kamis.py collect --start 2016-01-01` | 코드표의 모든 줄에 대해 **매일 가격** 수집 (`data/kamis_daily.csv`) | 코드표 줄 수 × 연도 수 |

- 코드표에서 필요 없는 줄(예: 수산물, 축산물)을 지우면 그만큼 호출이 줄어든다.
- 2단계에서 "앞부분이 빠졌다"고 나오면 `collect --chunk 90`(또는 30)으로 기간을 짧게 나눈다.
- 하루 한도가 걱정되면 `collect --max-calls 1000`처럼 나눠서 실행한다. 받은 조각은 `data/kamis_done.txt`에 기록되어, 다시 실행하면 이어서 받는다.
- 연속 5번 실패하면(인증 오류, 한도 초과 등) 멈춘다.

## 결과 열
`data/kamis_daily.csv`: date, cls(소매/도매), category, item_code, item_name, kind_code, kind_name, rank_code, rank, unit, county, price
- `county`가 "평균"인 줄이 전국 평균 가격이다.
- 가격은 원 단위 숫자이고, 값이 없는 날은 빈칸이다.
- 소매·도매는 단위가 다르다(예: 배추 소매 1포기, 도매 10kg). 비교할 때는 단위를 맞춘다.


---

# 농축수산물 데이터 수집 자동화

## 1. 구현 목적

기존에 수집한 데이터를 유지하면서 새롭게 공개되는 데이터를 자동으로 수집하고 갱신하기 위해 구현하였다. 매번 전체 기간의 데이터를 다시 수집하는 대신 최근 데이터를 재수집하여 API 호출 횟수를 줄이고, 중복 데이터 및 기존 데이터의 수정 사항을 반영하도록 구성하였다.

## 2. 자동 수집 대상

| 데이터 | 제공 기관 | 갱신 단위 | 실행 파일 |
|---|---|---|---|
| KAMIS 농축수산물 가격 | 한국농수산식품유통공사 | 일별 | `update_kamis.py` |
| ASOS 기상 관측 | 기상청 | 일별 | `update_asos.py` |
| KATSALE 농산물 도매시장 거래 | 한국농수산식품유통공사 | 일별 | `update_katsale.py` |
| WIPAN 수산물 위판 | 해양수산부 | 월별 | `update_wipan.py` |

도축실적, 사료, 가축질병, 수온 및 해양 관측 데이터는 기존 CSV를 유지하며 현재 자동 수집 대상에는 포함하지 않는다.

## 3. 디렉터리 구조

```text
data/
├── raw/
│   ├── kamis/
│   ├── asos/
│   ├── katsale/
│   ├── wipan/
│   ├── slaughter/
│   ├── sst/
│   ├── nifs/
│   ├── feed/
│   └── disease/
├── processed/
│   ├── daily/
│   ├── weekly/
│   └── monthly/
├── preprocessing/
├── backups/
├── logs/
├── state/
├── update_kamis.py
├── update_asos.py
├── update_katsale.py
├── update_wipan.py
├── run_all.py
├── cleanup_backups.py
├── log_config.py
├── crontab.txt
├── requirements.txt
├── .env.example
├── .env
└── .gitignore
```

## 4. 실행 환경 설정

- OS: Ubuntu / WSL
- Python: 3.12
- 가상환경: Conda
- 추후 AWS EC2 환경에서 운영 예정

프로젝트 루트 디렉터리에서 다음 명령어를 실행한다.

```bash
conda create -n p-project python=3.12 -y
conda activate p-project
pip install -r data/requirements.txt
```

환경변수 파일을 생성한다.

```bash
cp data/.env.example data/.env
```

`.env`에 발급받은 API 인증키를 입력한다.

```env
KAMIS_CERT_KEY=
KAMIS_CERT_ID=
DATA_GO_KR_KEY=
```

자동 갱신을 실행하기 전에 기존 CSV 데이터를 `data/raw/`의 데이터별 디렉터리에 배치해야 한다.

## 5. 자동 수집 실행 방법

### 전체 수집 테스트

```bash
python data/run_all.py --dry-run
```

수집 대상과 기존 데이터 상태를 확인하며 CSV를 수정하지 않는다. WIPAN의 경우 신규 월별 데이터 확인을 위해 API 목록을 조회한다.

### 전체 데이터 갱신

```bash
python data/run_all.py
```

KAMIS, ASOS, KATSALE, WIPAN 순서로 실행하며 모든 수집기가 정상 종료된 경우 백업 정리를 진행한다.

### 개별 데이터 갱신

```bash
python data/update_kamis.py
python data/update_asos.py
python data/update_katsale.py
python data/update_wipan.py
```

KAMIS, ASOS, KATSALE은 기존 데이터의 마지막 날짜를 기준으로 7일 전부터 전날까지 재수집한다.

```bash
python data/update_kamis.py --lookback 14
```

WIPAN은 신규 월별 API가 공개되었는지 확인하고 아직 수집하지 않은 월의 데이터를 가져온다.

## 6. 데이터 관리 방식

- 기존 CSV와 신규 수집 데이터를 비교하여 갱신한다.
- 데이터별 식별 기준을 사용하여 중복 데이터를 제거한다.
- API 응답 및 데이터 구조를 검증한다.
- 기존 CSV를 백업한 후 임시 파일을 통해 갱신한다.
- 통합 수집기 중복 실행을 방지한다.
- 수집 실패 시 해당 오류를 로그에 기록한다.

## 7. 백업 관리

기존 CSV는 갱신 전에 `data/backups/`에 저장한다.

백업 보관 정책은 다음과 같다.

- 최근 7일간 생성된 백업 보관
- 현재 월을 포함한 최근 3개월의 월별 최신 백업 보관
- 데이터별 가장 최근 백업은 항상 보관
- 나머지 오래된 백업은 자동 삭제

백업 삭제 대상 확인:

```bash
python data/cleanup_backups.py --dry-run
```

백업 정리 실행:

```bash
python data/cleanup_backups.py
```

## 8. 로그 관리

수집기별 실행 결과는 `data/logs/`에 저장한다.

| 로그 파일 | 내용 |
|---|---|
| `kamis.log` | KAMIS 수집 결과 |
| `asos.log` | ASOS 수집 결과 |
| `katsale.log` | KATSALE 수집 결과 |
| `wipan.log` | WIPAN 수집 결과 |
| `run_all.log` | 전체 수집 실행 결과 |
| `cleanup.log` | 백업 정리 결과 |

로그는 자정 기준으로 분리하며 이전 로그 파일을 최대 30개까지 보관한다.

```bash
tail -f data/logs/run_all.log
```

## 9. Cron 자동 실행

매일 오후 2시(KST)에 전체 데이터 수집을 실행하도록 설정한다.

```bash
crontab -e
```

```cron
0 14 * * * cd /home/user/p-project && /home/user/miniconda3/envs/p-project/bin/python /home/user/p-project/data/run_all.py
```

등록된 설정 확인:

```bash
crontab -l
```

`data/crontab.txt`에 자동 실행 설정을 별도로 보관한다. 다른 환경이나 AWS EC2에서 실행할 경우 프로젝트 경로, Python 경로 및 시스템 시간대를 확인해야 한다.

WSL이 종료된 상태에서는 예약된 작업이 실행되지 않는다.

## 10. 테스트 결과

2026년 12월 1일 기준 테스트 결과이다.

| 테스트 항목 | 결과 |
|---|---|
| KAMIS 데이터 갱신 | 성공 |
| ASOS 데이터 갱신 | 성공 |
| KATSALE 데이터 갱신 | 성공 |
| WIPAN 신규 월 확인 | 성공 |
| 전체 수집 실행 | 성공 |
| 반복 수집 시 데이터 행 수 유지 | 성공 |
| 백업 생성 | 성공 |
| 로그 기록 | 성공 |
| Cron 예약 실행(Dry-run) | 성공 |

전체 수집 테스트 소요 시간: 약 4분 19초

WIPAN 신규 월 전체 수집, 오래된 백업 삭제 및 날짜별 로그 분리의 실제 동작은 추가 검증이 필요하다.

## 11. GitHub 관리

API 인증키 및 대용량 데이터 파일은 GitHub에 업로드하지 않는다.

`.gitignore`를 통해 다음 항목을 제외한다.

- `.env`
- `raw/`
- `processed/`
- `backups/`
- `logs/`
- `state/`
- `__pycache__/`

GitHub에는 데이터 수집 및 관리에 필요한 소스 코드와 실행 환경 설정 파일을 업로드한다.

## 12. 향후 작업

- 일별, 주별, 월별 데이터 전처리 자동화
- 학습용 데이터셋 자동 갱신
- 가격 예측 모델 연동
- AWS EC2 배포 및 상시 운영