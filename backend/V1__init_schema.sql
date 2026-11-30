-- =====================================================
-- 갈래말래 DB 스키마 V1
-- PostgreSQL 16 / DB명: gallae , 비밀번호는 알아서 설정
-- 작성: 김지원
-- =====================================================

-- 1. 품목
CREATE TABLE item (
    id          BIGSERIAL PRIMARY KEY,
    kamis_code  VARCHAR(50)  NOT NULL,
    name        VARCHAR(100) NOT NULL,
    variety     VARCHAR(100),
    category    VARCHAR(20)  NOT NULL,
    unit        VARCHAR(20),
    UNIQUE (kamis_code)
);

-- 2. KAMIS 품목 <-> 정산정보(가락시장) 품목 대응
CREATE TABLE item_market_map (
    id           BIGSERIAL PRIMARY KEY,
    item_id      BIGINT       NOT NULL REFERENCES item(id),
    market_name  VARCHAR(100) NOT NULL,
    UNIQUE (item_id, market_name)
);

-- 3. 일별 가격 (KAMIS 소매/도매)
CREATE TABLE price_daily (
    item_id         BIGINT NOT NULL REFERENCES item(id),
    price_date      DATE   NOT NULL,
    retail_price    INTEGER,
    wholesale_price INTEGER,
    PRIMARY KEY (item_id, price_date)
);

-- 4. 도매시장 거래량 (가락시장, 산지별)
CREATE TABLE trade_volume (
    item_id      BIGINT      NOT NULL REFERENCES item(id),
    trade_date   DATE        NOT NULL,
    origin_sido  VARCHAR(20) NOT NULL,
    volume_kg    NUMERIC(14,2),
    amount_won   BIGINT,
    PRIMARY KEY (item_id, trade_date, origin_sido)
);

-- 5. 기상 관측소 / 일별 날씨
CREATE TABLE weather_station (
    id    INTEGER PRIMARY KEY,
    name  VARCHAR(50) NOT NULL,
    sido  VARCHAR(20) NOT NULL
);

CREATE TABLE weather_daily (
    station_id  INTEGER NOT NULL REFERENCES weather_station(id),
    obs_date    DATE    NOT NULL,
    avg_temp    NUMERIC(5,2),
    min_temp    NUMERIC(5,2),
    max_temp    NUMERIC(5,2),
    rainfall    NUMERIC(6,2),
    sunshine    NUMERIC(5,2),
    snowfall    NUMERIC(6,2),
    humidity    NUMERIC(5,2),
    wind_speed  NUMERIC(5,2),
    PRIMARY KEY (station_id, obs_date)
);

-- 6. 예측 결과 
CREATE TABLE forecast (
    id              BIGSERIAL PRIMARY KEY,
    item_id         BIGINT   NOT NULL REFERENCES item(id),
    base_date       DATE     NOT NULL,
    horizon_days    SMALLINT NOT NULL CHECK (horizon_days IN (7, 14, 28)),
    predicted_price INTEGER  NOT NULL,
    lower_price     INTEGER,
    upper_price     INTEGER,
    change_rate     NUMERIC(6,4),
    decision        VARCHAR(10),
    model_version   VARCHAR(50),
    created_at      TIMESTAMP NOT NULL DEFAULT now(),
    UNIQUE (item_id, base_date, horizon_days, model_version)
);
CREATE INDEX idx_forecast_latest ON forecast (item_id, base_date DESC);

-- 7. 예측 근거 (SHAP)
CREATE TABLE forecast_factor (
    id            BIGSERIAL PRIMARY KEY,
    forecast_id   BIGINT        NOT NULL REFERENCES forecast(id) ON DELETE CASCADE,
    factor_name   VARCHAR(100)  NOT NULL,
    contribution  NUMERIC(8,4)  NOT NULL,
    factor_value  NUMERIC(14,4)
);

-- 8. 성적표
CREATE TABLE scorecard (
    id             BIGSERIAL PRIMARY KEY,
    scope_type     VARCHAR(10) NOT NULL,
    scope_id       VARCHAR(50),
    horizon_days   SMALLINT    NOT NULL,
    period_start   DATE        NOT NULL,
    period_end     DATE        NOT NULL,
    mape           NUMERIC(6,3),
    baseline_mape  NUMERIC(6,3),
    direction_hit  NUMERIC(5,2),
    range_hit      NUMERIC(5,2),
    model_version  VARCHAR(50)
);

-- 9. 관심 품목 / 메뉴 (부가 기능)
CREATE TABLE watchlist (
    user_key  VARCHAR(100) NOT NULL,
    item_id   BIGINT       NOT NULL REFERENCES item(id),
    PRIMARY KEY (user_key, item_id)
);

CREATE TABLE menu (
    id        BIGSERIAL PRIMARY KEY,
    user_key  VARCHAR(100) NOT NULL,
    name      VARCHAR(100) NOT NULL
);

CREATE TABLE menu_ingredient (
    menu_id   BIGINT       NOT NULL REFERENCES menu(id) ON DELETE CASCADE,
    item_id   BIGINT       NOT NULL REFERENCES item(id),
    quantity  NUMERIC(8,2) NOT NULL,
    PRIMARY KEY (menu_id, item_id)
);

-- =====================================================
-- COMMENT (테이블·컬럼 설명, DB에 저장되어 pgAdmin/DBeaver에서 보임)
-- =====================================================

-- 1. item
COMMENT ON TABLE  item IS '품목 마스터 (KAMIS 품목·품종 183개, 예측 단위)';
COMMENT ON COLUMN item.id         IS '품목 PK (내부 ID)';
COMMENT ON COLUMN item.kamis_code IS 'KAMIS 품목+품종 코드 (수집 데이터와 연결하는 키)';
COMMENT ON COLUMN item.name       IS '품목명 (예: 배추, 시금치)';
COMMENT ON COLUMN item.variety    IS '품종 (예: 고랭지, 가을). 없으면 NULL';
COMMENT ON COLUMN item.category   IS '부류: 채소/과일/수산/축산/식량작물/특용작물';
COMMENT ON COLUMN item.unit       IS '가격 기준 단위 (예: kg, 10개)';

-- 2. item_market_map
COMMENT ON TABLE  item_market_map IS 'KAMIS 품목 ↔ 가락시장 정산정보 품목명 대응표';
COMMENT ON COLUMN item_market_map.item_id     IS 'item.id 참조';
COMMENT ON COLUMN item_market_map.market_name IS '정산정보(거래량 데이터)에서 쓰는 품목명';

-- 3. price_daily
COMMENT ON TABLE  price_daily IS '품목별 일별 가격 (KAMIS, 2016~, 약 111만 행)';
COMMENT ON COLUMN price_daily.item_id         IS 'item.id 참조';
COMMENT ON COLUMN price_daily.price_date      IS '가격 조사일';
COMMENT ON COLUMN price_daily.retail_price    IS '소매가 (전국 평균, 원). 예측 대상값. 결측은 NULL';
COMMENT ON COLUMN price_daily.wholesale_price IS '도매가 (원). 소매가보다 먼저 움직이는 선행 신호. 결측은 NULL';

-- 4. trade_volume
COMMENT ON TABLE  trade_volume IS '가락시장 품목·산지별 일 거래량 (정산정보, 2018~)';
COMMENT ON COLUMN trade_volume.item_id     IS 'item.id 참조';
COMMENT ON COLUMN trade_volume.trade_date  IS '거래일';
COMMENT ON COLUMN trade_volume.origin_sido IS '산지 시·도 (산지 가중 날씨 계산에 사용)';
COMMENT ON COLUMN trade_volume.volume_kg   IS '반입량 (kg)';
COMMENT ON COLUMN trade_volume.amount_won  IS '거래금액 (원)';

-- 5. weather_station / weather_daily
COMMENT ON TABLE  weather_station IS '기상청 ASOS 관측소 (주산지 중심 30곳)';
COMMENT ON COLUMN weather_station.id   IS 'ASOS 지점번호';
COMMENT ON COLUMN weather_station.name IS '관측소명';
COMMENT ON COLUMN weather_station.sido IS '관측소 소재 시·도 (산지와 연결하는 키)';

COMMENT ON TABLE  weather_daily IS '관측소별 일별 날씨 (기상청 ASOS, 2006~)';
COMMENT ON COLUMN weather_daily.station_id IS 'weather_station.id 참조';
COMMENT ON COLUMN weather_daily.obs_date   IS '관측일';
COMMENT ON COLUMN weather_daily.avg_temp   IS '평균기온 (℃)';
COMMENT ON COLUMN weather_daily.min_temp   IS '최저기온 (℃)';
COMMENT ON COLUMN weather_daily.max_temp   IS '최고기온 (℃)';
COMMENT ON COLUMN weather_daily.rainfall   IS '일 강수량 (mm)';
COMMENT ON COLUMN weather_daily.sunshine   IS '일조시간 (hr)';
COMMENT ON COLUMN weather_daily.snowfall   IS '일 신적설 (cm)';
COMMENT ON COLUMN weather_daily.humidity   IS '평균 상대습도 (%)';
COMMENT ON COLUMN weather_daily.wind_speed IS '평균 풍속 (m/s)';

-- 6. forecast
COMMENT ON TABLE  forecast IS '모델 예측 결과 (AI 배치가 적재, 백엔드는 조회만)';
COMMENT ON COLUMN forecast.item_id         IS 'item.id 참조';
COMMENT ON COLUMN forecast.base_date       IS '예측 기준일 (이 날짜까지의 데이터로 예측)';
COMMENT ON COLUMN forecast.horizon_days    IS '예측 시점: 7/14/28일 뒤';
COMMENT ON COLUMN forecast.predicted_price IS '예측 소매가 (원)';
COMMENT ON COLUMN forecast.lower_price     IS '예측 범위 하한 (10% 분위)';
COMMENT ON COLUMN forecast.upper_price     IS '예측 범위 상한 (90% 분위)';
COMMENT ON COLUMN forecast.change_rate     IS '기준일 가격 대비 예상 변화율 (0.11 = +11%)';
COMMENT ON COLUMN forecast.decision        IS '구매 판단: BUY(지금 사세요) / WAIT(기다리세요)';
COMMENT ON COLUMN forecast.model_version   IS '예측에 쓴 모델 버전 (모델 비교·롤백용)';
COMMENT ON COLUMN forecast.created_at      IS '적재 시각';

-- 7. forecast_factor
COMMENT ON TABLE  forecast_factor IS '예측별 요인 기여도 (SHAP, "왜 이렇게 예측했나요?")';
COMMENT ON COLUMN forecast_factor.forecast_id  IS 'forecast.id 참조 (예측 삭제 시 함께 삭제)';
COMMENT ON COLUMN forecast_factor.factor_name  IS '요인명 (예: 도매가 7일 변화율, 반입량 작년 대비)';
COMMENT ON COLUMN forecast_factor.contribution IS '예측에 대한 기여도 (+면 상승 요인, -면 하락 요인)';
COMMENT ON COLUMN forecast_factor.factor_value IS '해당 요인의 실제 값';

-- 8. scorecard
COMMENT ON TABLE  scorecard IS '예측 성적표 (과거 예측 vs 실제, 기준선 비교)';
COMMENT ON COLUMN scorecard.scope_type    IS '집계 범위: ALL(전체) / CATEGORY(부류) / ITEM(품목)';
COMMENT ON COLUMN scorecard.scope_id      IS 'CATEGORY면 부류명, ITEM이면 item.id, ALL이면 NULL';
COMMENT ON COLUMN scorecard.horizon_days  IS '예측 시점 (7/14/28일)';
COMMENT ON COLUMN scorecard.period_start  IS '평가 기간 시작일';
COMMENT ON COLUMN scorecard.period_end    IS '평가 기간 종료일';
COMMENT ON COLUMN scorecard.mape          IS '모델 평균 절대 오차율 (%)';
COMMENT ON COLUMN scorecard.baseline_mape IS '기준선(오늘 가격 그대로 등) 오차율 (%)';
COMMENT ON COLUMN scorecard.direction_hit IS '방향 적중률 (%, 3% 이상 움직인 경우만 집계)';
COMMENT ON COLUMN scorecard.range_hit     IS '예측 범위 적중률 (%, 80% 범위 안에 실제값이 든 비율)';
COMMENT ON COLUMN scorecard.model_version IS '평가한 모델 버전';

-- 9. watchlist / menu (부가 기능)
COMMENT ON TABLE  watchlist IS '관심 품목 (로그인 없이 user_key로 구분)';
COMMENT ON COLUMN watchlist.user_key IS '사용자 식별자 (브라우저 UUID 등)';
COMMENT ON COLUMN watchlist.item_id  IS 'item.id 참조';

COMMENT ON TABLE  menu IS '사용자 메뉴 (메뉴 원가 계산, 부가 기능)';
COMMENT ON COLUMN menu.user_key IS '사용자 식별자';
COMMENT ON COLUMN menu.name     IS '메뉴 이름';

COMMENT ON TABLE  menu_ingredient IS '메뉴별 재료와 수량';
COMMENT ON COLUMN menu_ingredient.menu_id  IS 'menu.id 참조';
COMMENT ON COLUMN menu_ingredient.item_id  IS 'item.id 참조';
COMMENT ON COLUMN menu_ingredient.quantity IS '재료 수량 (item.unit 기준)';
