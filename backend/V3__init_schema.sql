BEGIN;

-- =====================================================
-- 갈래말래 통합 PostgreSQL 스키마
-- PostgreSQL 16 이상
-- =====================================================

-- 1. 농산물 시계열 마스터
CREATE TABLE series (
    series_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    market VARCHAR(10) NOT NULL
        CHECK (market IN ('소매', '도매')),
    "group" VARCHAR(10) NOT NULL
        CHECK ("group" = '농산'),
    category VARCHAR(20) NOT NULL,
    item_name VARCHAR(50) NOT NULL,
    series_name VARCHAR(100) NOT NULL,
    sid VARCHAR(150) NOT NULL,
    unit VARCHAR(30),
    kg_per_unit NUMERIC(10,4),
    first_date DATE,
    last_date DATE,
    n_days INTEGER,
    UNIQUE (market, sid)
);

-- 2. 실제 가격
CREATE TABLE price_daily (
    series_id INTEGER NOT NULL REFERENCES series(series_id),
    date DATE NOT NULL,
    price NUMERIC(12,2) NOT NULL CHECK (price > 0),
    unit VARCHAR(30),
    kind_used VARCHAR(100),
    rank_used VARCHAR(30),
    PRIMARY KEY (series_id, date)
);

-- 3. AI 예측 결과
CREATE TABLE prediction (
    series_id INTEGER NOT NULL REFERENCES series(series_id),
    base_date DATE NOT NULL,
    horizon_days INTEGER NOT NULL
        CHECK (horizon_days IN (1,2,3,4,5,6,7,14,21,28)),
    target_date DATE NOT NULL,
    model VARCHAR(60) NOT NULL,
    pred_price NUMERIC(12,2),
    pred_low80 NUMERIC(12,2),
    pred_high80 NUMERIC(12,2),
    pred_low90 NUMERIC(12,2),
    pred_high90 NUMERIC(12,2),
    actual_price NUMERIC(12,2),
    price_unit VARCHAR(30),
    prediction_type VARCHAR(10) NOT NULL
        CHECK (prediction_type IN ('BACKTEST', 'LIVE')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (
        series_id, base_date, horizon_days,
        model, prediction_type
    )
);

-- 4. AI 모델 성능
CREATE TABLE model_score (
    series_id INTEGER NOT NULL REFERENCES series(series_id),
    horizon_days INTEGER NOT NULL
        CHECK (horizon_days IN (1,2,3,4,5,6,7,14,21,28)),
    model VARCHAR(60) NOT NULL,
    period VARCHAR(20) NOT NULL,
    mape NUMERIC(8,2),
    direction_hit NUMERIC(6,1),
    n INTEGER,
    coverage80 NUMERIC(6,1),
    coverage90 NUMERIC(6,1),
    baseline_mape NUMERIC(10,4),
    range_width80 NUMERIC(12,4),
    PRIMARY KEY (series_id, horizon_days, model, period)
);

-- 4-1. 전체 및 부류별 AI 모델 성능
CREATE TABLE model_score_summary (
    scope_type VARCHAR(10) NOT NULL
        CHECK (scope_type IN ('ALL', 'CATEGORY')),
    scope_id VARCHAR(50) NOT NULL,
    horizon_days INTEGER NOT NULL
        CHECK (horizon_days IN (1,2,3,4,5,6,7,14,21,28)),
    model VARCHAR(60) NOT NULL,
    period VARCHAR(20) NOT NULL,
    mape NUMERIC(8,2),
    baseline_mape NUMERIC(10,4),
    direction_hit NUMERIC(6,1),
    n INTEGER,
    coverage80 NUMERIC(6,1),
    coverage90 NUMERIC(6,1),
    range_width80 NUMERIC(12,4),
    CHECK (
        (scope_type = 'ALL' AND scope_id = '전체')
        OR
        (scope_type = 'CATEGORY' AND scope_id <> '전체')
    ),
    PRIMARY KEY (
        scope_type, scope_id,
        horizon_days, model, period
    )
);

-- 5. 지역 묶음별 기상정보
CREATE TABLE weather_daily (
    region_group VARCHAR(10) NOT NULL,
    date DATE NOT NULL,
    temp_avg NUMERIC(6,2),
    temp_min NUMERIC(6,2),
    temp_max NUMERIC(6,2),
    rain_mm NUMERIC(8,2),
    sunshine_hr NUMERIC(6,2),
    snow_cm NUMERIC(6,2),
    humidity NUMERIC(6,2),
    wind_max NUMERIC(6,2),
    frost_share NUMERIC(5,3),
    cold_share NUMERIC(5,3),
    heat_share NUMERIC(5,3),
    heavy_rain_share NUMERIC(5,3),
    PRIMARY KEY (region_group, date)
);

-- 6. 가락시장 소분류별 정산정보
CREATE TABLE katsale_daily (
    date DATE NOT NULL,
    lcls VARCHAR(30),
    mcls VARCHAR(50) NOT NULL,
    scls VARCHAR(100),
    qty_kg NUMERIC(14,1),
    amount NUMERIC(16,0),
    UNIQUE NULLS NOT DISTINCT (date, lcls, mcls, scls)
);

-- 7. 가락시장 지역 묶음별 반입량
CREATE TABLE katsale_origin_daily (
    date DATE NOT NULL,
    lcls VARCHAR(30),
    mcls VARCHAR(50) NOT NULL,
    region_group VARCHAR(10) NOT NULL,
    qty_kg NUMERIC(14,1),
    UNIQUE NULLS NOT DISTINCT (
        date, lcls, mcls, region_group
    )
);

-- 8. 시계열과 가락시장 품목 매핑
CREATE TABLE series_market_map (
    series_id INTEGER PRIMARY KEY REFERENCES series(series_id),
    market_mcls VARCHAR(50),
    scls_keywords VARCHAR(100),
    map_method TEXT,
    has_katsale BOOLEAN NOT NULL DEFAULT FALSE,
    price_unit VARCHAR(30)
);

-- 9. 기상 관측소 마스터
CREATE TABLE weather_station (
    id INTEGER PRIMARY KEY,
    name VARCHAR(50) NOT NULL,
    sido VARCHAR(20) NOT NULL
);

-- 10. 관측소별 상세 기상정보
CREATE TABLE weather_station_daily (
    station_id INTEGER NOT NULL REFERENCES weather_station(id),
    obs_date DATE NOT NULL,
    avg_temp NUMERIC(5,2),
    min_temp NUMERIC(5,2),
    max_temp NUMERIC(5,2),
    rainfall NUMERIC(6,2),
    hr1_max_rain NUMERIC(6,2),
    sunshine NUMERIC(5,2),
    snowfall NUMERIC(6,2),
    humidity NUMERIC(5,2),
    wind_speed NUMERIC(5,2),
    max_wind NUMERIC(5,2),
    max_ins_wind NUMERIC(5,2),
    PRIMARY KEY (station_id, obs_date)
);

-- 11. 시계열별 거래량 및 거래금액
CREATE TABLE trade_item_daily (
    series_id INTEGER NOT NULL REFERENCES series(series_id),
    trade_date DATE NOT NULL,
    volume_kg NUMERIC(14,2) NOT NULL,
    amount_won BIGINT NOT NULL,
    PRIMARY KEY (series_id, trade_date)
);

-- 12. 상세 산지별 거래량 및 거래금액
CREATE TABLE trade_origin_daily (
    lcls VARCHAR(30) NOT NULL,
    market_mcls VARCHAR(50) NOT NULL,
    trade_date DATE NOT NULL,
    origin_sido VARCHAR(20) NOT NULL,
    volume_kg NUMERIC(14,2) NOT NULL,
    amount_won BIGINT NOT NULL,
    PRIMARY KEY (
        lcls, market_mcls, trade_date, origin_sido
    )
);

-- 13. AI 예측 요인
CREATE TABLE forecast_factor (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    series_id INTEGER NOT NULL,
    base_date DATE NOT NULL,
    horizon_days INTEGER NOT NULL,
    model VARCHAR(60) NOT NULL,
    prediction_type VARCHAR(10) NOT NULL,
    factor_name VARCHAR(100) NOT NULL,
    contribution NUMERIC(14,6) NOT NULL,
    factor_value NUMERIC(20,6),
    FOREIGN KEY (
        series_id, base_date, horizon_days,
        model, prediction_type
    ) REFERENCES prediction (
        series_id, base_date, horizon_days,
        model, prediction_type
    ) ON DELETE CASCADE,
    UNIQUE (
        series_id, base_date, horizon_days,
        model, prediction_type, factor_name
    )
);

-- 14. 관심 품목
CREATE TABLE watchlist (
    user_key VARCHAR(100) NOT NULL,
    series_id INTEGER NOT NULL REFERENCES series(series_id),
    PRIMARY KEY (user_key, series_id)
);

-- 15. 사용자 메뉴
CREATE TABLE menu (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_key VARCHAR(100) NOT NULL,
    name VARCHAR(100) NOT NULL
);

-- 16. 메뉴별 재료
CREATE TABLE menu_ingredient (
    menu_id BIGINT NOT NULL REFERENCES menu(id) ON DELETE CASCADE,
    series_id INTEGER NOT NULL REFERENCES series(series_id),
    quantity NUMERIC(8,2) NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (menu_id, series_id)
);

-- 조회 성능을 위한 인덱스
CREATE INDEX idx_price_date
    ON price_daily(date);

CREATE INDEX idx_pred_target
    ON prediction(series_id, target_date);

CREATE INDEX idx_prediction_latest
    ON prediction(series_id, prediction_type, base_date DESC);

CREATE INDEX idx_series_market_category
    ON series(market, category);

CREATE INDEX idx_katsale_mcls_date
    ON katsale_daily(mcls, date);

CREATE INDEX idx_katsale_origin_mcls_date
    ON katsale_origin_daily(mcls, date);

CREATE INDEX idx_trade_item_daily_date
    ON trade_item_daily(trade_date);

CREATE INDEX idx_trade_origin_daily_mcls_date
    ON trade_origin_daily(market_mcls, trade_date);

CREATE INDEX idx_trade_origin_daily_date
    ON trade_origin_daily(trade_date);

CREATE INDEX idx_trade_origin_daily_region
    ON trade_origin_daily(origin_sido, trade_date);

CREATE INDEX idx_weather_station_daily_date
    ON weather_station_daily(obs_date);

-- =====================================================
-- 17. 사용자 계정 및 개인화 서비스
-- Source: backend/src/main/resources/db/accounts.sql
-- =====================================================

-- 회원, 로그인 세션, 사용자별 즐겨찾기·장바구니.
-- 서버가 켜질 때마다 실행된다 (application.properties의 spring.sql.init). 이미 있으면 건너뛴다.

CREATE TABLE IF NOT EXISTS app_user (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email         VARCHAR(254) NOT NULL UNIQUE,      -- 소문자로 저장
    name          VARCHAR(40)  NOT NULL,
    password_hash VARCHAR(200) NOT NULL,             -- pbkdf2-sha256$반복$솔트$해시
    created_at    TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_session (
    token_hash VARCHAR(64) PRIMARY KEY,              -- 토큰의 SHA-256. 토큰 자체는 저장하지 않는다
    user_id    BIGINT NOT NULL REFERENCES app_user (id) ON DELETE CASCADE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE INDEX IF NOT EXISTS user_session_user_idx ON user_session (user_id);

-- item_code는 프론트엔드 품목 id (cabbage, pork …). item 테이블과 id를 맞추면 watchlist로 옮길 수 있다.
CREATE TABLE IF NOT EXISTS user_favorite (
    user_id    BIGINT      NOT NULL REFERENCES app_user (id) ON DELETE CASCADE,
    item_code  VARCHAR(40) NOT NULL,
    sort_order INT         NOT NULL,
    PRIMARY KEY (user_id, item_code)
);

CREATE TABLE IF NOT EXISTS user_cart_item (
    user_id    BIGINT      NOT NULL REFERENCES app_user (id) ON DELETE CASCADE,
    item_code  VARCHAR(40) NOT NULL,
    qty_kg     INT         NOT NULL CHECK (qty_kg BETWEEN 1 AND 999),
    sort_order INT         NOT NULL,
    PRIMARY KEY (user_id, item_code)
);

-- 당일 농산물 실제 가격
CREATE TABLE price_today (
    series_id INTEGER NOT NULL
        REFERENCES series(series_id),
    date DATE NOT NULL,
    price NUMERIC(12,2) NOT NULL
        CHECK (price > 0),
    unit VARCHAR(30) NOT NULL,
    kind_used VARCHAR(100),
    rank_used VARCHAR(30),
    collected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (series_id, date)
);

CREATE INDEX idx_price_today_date
    ON price_today(date);

COMMIT;
