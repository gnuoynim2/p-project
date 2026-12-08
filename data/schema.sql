-- 갈래말래 PostgreSQL 테이블 (preprocess.py 가 만듦)
-- 적재 예시 (psql):  \copy series FROM 'data/clean/series.csv' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')

-- ① 서비스에 꼭 필요한 표 ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS series (            -- 품목·품종 (시계열) 목록
    series_id    INTEGER PRIMARY KEY,
    market       VARCHAR(10)  NOT NULL,          -- 소매 / 도매
    "group"      VARCHAR(10)  NOT NULL,          -- 농산 / 축산 / 수산
    category     VARCHAR(20)  NOT NULL,          -- KAMIS 부류 (채소류 등)
    item_name    VARCHAR(50)  NOT NULL,          -- 품목 (배추)
    series_name  VARCHAR(100) NOT NULL,          -- 품종 (제철, 후지 …)
    sid          VARCHAR(150) NOT NULL,          -- 품목|품종 (모델에서 쓰는 이름)
    unit         VARCHAR(30),                    -- 가격 단위 (10kg, 1포기, 100g …)
    kg_per_unit  NUMERIC(10,4),                  -- 단위 무게(kg). 가격 ÷ 이 값 = kg당 가격. 무게 단위가 아니면 NULL
    first_date   DATE,
    last_date    DATE,
    n_days       INTEGER
);

CREATE TABLE IF NOT EXISTS price_daily (       -- 실제 가격
    series_id    INTEGER NOT NULL REFERENCES series(series_id),
    date         DATE    NOT NULL,
    price        NUMERIC(12,2) NOT NULL,         -- 원
    unit         VARCHAR(30),
    kind_used    VARCHAR(100),                   -- 그날 쓴 품종 (제철 시계열은 봄·고랭지 등)
    rank_used    VARCHAR(30),                    -- 그날 쓴 등급
    PRIMARY KEY (series_id, date)
);

CREATE TABLE IF NOT EXISTS prediction (        -- 모델 예측 (train_model.py → results_wholesale/prediction_db.csv)
    series_id    INTEGER NOT NULL REFERENCES series(series_id),
    base_date    DATE    NOT NULL,               -- 예측한 날 (이 날까지의 자료만 사용)
    horizon_days INTEGER NOT NULL,               -- 1~7 / 14 / 21 / 28
    target_date  DATE    NOT NULL,               -- base_date + horizon_days (평일만)
    model        VARCHAR(60) NOT NULL,           -- 예: LightGBM version_1
    pred_price   NUMERIC(12,2),                  -- 예측값 (화면의 점선)
    pred_low80   NUMERIC(12,2),                  -- 80% 범위 아래
    pred_high80  NUMERIC(12,2),                  -- 80% 범위 위
    pred_low90   NUMERIC(12,2),                  -- 90% 범위 아래
    pred_high90  NUMERIC(12,2),                  -- 90% 범위 위
    actual_price NUMERIC(12,2),                  -- 지나간 날이면 실제값, 아니면 빈칸
    price_unit   VARCHAR(30),                    -- 원/kg (kg 환산 안 되는 품목은 원/50개 등)
    PRIMARY KEY (series_id, base_date, horizon_days, model)
);

CREATE TABLE IF NOT EXISTS model_score (       -- 예측 성적표 (train_model.py → results_wholesale/model_score_db.csv)
    series_id    INTEGER NOT NULL REFERENCES series(series_id),
    horizon_days INTEGER NOT NULL,
    model        VARCHAR(60) NOT NULL,
    period       VARCHAR(20) NOT NULL,           -- 시험 2025~
    mape         NUMERIC(8,2),                   -- 평균 오차율 %
    direction_hit NUMERIC(6,1),                  -- 방향 적중률 %
    n            INTEGER,
    coverage80   NUMERIC(6,1),                   -- 실제 가격이 80% 범위 안에 들어간 비율 %
    coverage90   NUMERIC(6,1),                   -- 실제 가격이 90% 범위 안에 들어간 비율 %
    PRIMARY KEY (series_id, horizon_days, model, period)
);

-- ② 참고 자료 표 (화면에 원인·이슈를 보여 줄 때 사용, 없어도 서비스는 동작) ──────────
CREATE TABLE IF NOT EXISTS weather_daily (
    region_group VARCHAR(10) NOT NULL, date DATE NOT NULL,
    temp_avg NUMERIC(6,2), temp_min NUMERIC(6,2), temp_max NUMERIC(6,2), rain_mm NUMERIC(8,2),
    sunshine_hr NUMERIC(6,2), snow_cm NUMERIC(6,2), humidity NUMERIC(6,2), wind_max NUMERIC(6,2),
    frost_share NUMERIC(5,3), cold_share NUMERIC(5,3), heat_share NUMERIC(5,3), heavy_rain_share NUMERIC(5,3),
    PRIMARY KEY (region_group, date)
);
CREATE TABLE IF NOT EXISTS katsale_daily (
    date DATE NOT NULL, lcls VARCHAR(30), mcls VARCHAR(50), scls VARCHAR(100),
    qty_kg NUMERIC(14,1), amount NUMERIC(16,0)
);
CREATE TABLE IF NOT EXISTS katsale_origin_daily (
    date DATE NOT NULL, lcls VARCHAR(30), mcls VARCHAR(50), region_group VARCHAR(10), qty_kg NUMERIC(14,1)
);
CREATE TABLE IF NOT EXISTS wipan_daily (
    date DATE NOT NULL, code VARCHAR(20), item VARCHAR(50), state_group VARCHAR(10),
    kg NUMERIC(14,1), amount NUMERIC(16,0)
);
CREATE TABLE IF NOT EXISTS slaughter_daily (
    date DATE PRIMARY KEY, cattle INTEGER, hanwoo INTEGER, dairy_cow INTEGER, beef_cattle INTEGER, pig INTEGER,
    chicken INTEGER, broiler INTEGER, samgye INTEGER, spent_hen INTEGER, native_chicken INTEGER, duck INTEGER
);
CREATE TABLE IF NOT EXISTS sst_daily (           -- 해역별 수온(℃)과 평년 대비 편차
    date DATE PRIMARY KEY,
    west_sst NUMERIC(6,3), west_anom NUMERIC(6,3), south_sst NUMERIC(6,3), south_anom NUMERIC(6,3),
    jeju_sst NUMERIC(6,3), jeju_anom NUMERIC(6,3), east_sst NUMERIC(6,3), east_anom NUMERIC(6,3),
    ecs_north_sst NUMERIC(6,3), ecs_north_anom NUMERIC(6,3)
);
CREATE TABLE IF NOT EXISTS disease_event (
    date DATE NOT NULL, disease_code VARCHAR(10), disease_name VARCHAR(50), species VARCHAR(50),
    region_code VARCHAR(10), heads INTEGER
);
CREATE INDEX IF NOT EXISTS idx_price_date ON price_daily(date);
CREATE INDEX IF NOT EXISTS idx_pred_target ON prediction(series_id, target_date);
-- forecast_latest.csv (가장 최근 날짜 기준 앞으로의 예측)도 prediction 테이블에 같은 형식으로 넣으면 됨 (actual_price 는 빈칸)
