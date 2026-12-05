-- =====================================================
-- 갈래말래 DB 스키마 V2 (농산물 통합 스키마)
-- PostgreSQL 16 / DB명: gallae
-- =====================================================

-- 1. 품목 (= 농산물 가격 시계열 단위)
CREATE TABLE item (
    id               BIGSERIAL PRIMARY KEY,
    sid              VARCHAR(100) NOT NULL,   -- '품목|품종' (예: 배추|제철, 사과|후지)
    item_name        VARCHAR(50)  NOT NULL,
    series           VARCHAR(50)  NOT NULL,
    category         VARCHAR(20)  NOT NULL,
    unit             VARCHAR(30),
    kamis_item_code  VARCHAR(10),             -- KAMIS 품목코드 (예: 211). 수집·최신화에 사용
    UNIQUE (sid)
);

-- 2. 시계열 <-> 정산정보(가락시장) 품목 대응 (item_map_used.csv 기준)
CREATE TABLE item_market_map (
    item_id        BIGINT PRIMARY KEY REFERENCES item(id),
    market_mcls    VARCHAR(50) NOT NULL,      -- 정산정보 중분류명 (예: 배추)
    scls_keywords  VARCHAR(100),              -- 소분류 필터 키워드 (없으면 NULL)
    map_method     VARCHAR(100)               -- 연결 방식 (이름 같음 / 수동 규칙 등)
);

-- 3. 일별 가격 (농산물 시계열 단위)
CREATE TABLE price_daily (
    item_id         BIGINT NOT NULL REFERENCES item(id),
    price_date      DATE   NOT NULL,
    retail_price    INTEGER,                  -- 소매가 (원)
    wholesale_price NUMERIC(12,1),            -- 도매가 (도매 단위 그대로, 소수점 있음)
    kind_used       VARCHAR(50),              -- 그날 쓴 KAMIS 품종 (배추: 봄/고랭지/가을/월동)
    PRIMARY KEY (item_id, price_date)
);

-- 4. 도매시장 거래량 (가락시장)
-- 품목별 및 산지별 집계 단위 분리

CREATE TABLE trade_item_daily (
    item_id       BIGINT NOT NULL REFERENCES item(id),
    trade_date    DATE NOT NULL,
    volume_kg     NUMERIC(14,2) NOT NULL,
    amount_won    BIGINT NOT NULL,

    PRIMARY KEY (item_id, trade_date)
);


-- 2. 중분류별 산지별 일 거래량
CREATE TABLE trade_origin_daily (
    market_mcls   VARCHAR(50) NOT NULL,
    trade_date    DATE NOT NULL,
    origin_sido   VARCHAR(20) NOT NULL,
    volume_kg     NUMERIC(14,2) NOT NULL,
    amount_won    BIGINT NOT NULL,

    PRIMARY KEY (
        market_mcls,
        trade_date,
        origin_sido
    )
);


-- 3. 날짜 기준 조회용 인덱스
CREATE INDEX idx_trade_item_daily_date
    ON trade_item_daily (trade_date);

CREATE INDEX idx_trade_origin_daily_date
    ON trade_origin_daily (trade_date);


-- 4. 산지별 기간 조회용 인덱스
CREATE INDEX idx_trade_origin_daily_region
    ON trade_origin_daily (
        origin_sido,
        trade_date
    );


-- 5. trade_item_daily 설명
COMMENT ON TABLE trade_item_daily IS
    '가락시장 소분류 매핑 기준 시계열별 일 거래량. 매핑 범위가 겹칠 수 있어 시계열 간 단순 합산에 주의';

COMMENT ON COLUMN trade_item_daily.item_id IS
    'item.id 참조';

COMMENT ON COLUMN trade_item_daily.trade_date IS
    '거래일';

COMMENT ON COLUMN trade_item_daily.volume_kg IS
    '일 거래량(kg). 원본 음수 값 허용';

COMMENT ON COLUMN trade_item_daily.amount_won IS
    '일 거래금액(원). 원본 음수 값 허용';


-- 6. trade_origin_daily 설명
COMMENT ON TABLE trade_origin_daily IS
    '가락시장 중분류별 산지별 일 거래량. 개별 품종이 아닌 중분류 전체 기준';

COMMENT ON COLUMN trade_origin_daily.market_mcls IS
    '가락시장 중분류명. item_market_map.market_mcls와 연결';

COMMENT ON COLUMN trade_origin_daily.trade_date IS
    '거래일';

COMMENT ON COLUMN trade_origin_daily.origin_sido IS
    '정규화된 국내 산지명 또는 해외 국가명 및 미상';

COMMENT ON COLUMN trade_origin_daily.volume_kg IS
    '산지별 일 거래량(kg). 원본 음수 값 허용';

COMMENT ON COLUMN trade_origin_daily.amount_won IS
    '산지별 일 거래금액(원). 원본 음수 값 허용';

-- 5. 기상 관측소 / 일별 날씨
CREATE TABLE weather_station (
    id    INTEGER PRIMARY KEY,
    name  VARCHAR(50) NOT NULL,
    sido  VARCHAR(20) NOT NULL
);

CREATE TABLE weather_daily (
    station_id    INTEGER NOT NULL REFERENCES weather_station(id),
    obs_date      DATE    NOT NULL,
    avg_temp      NUMERIC(5,2),
    min_temp      NUMERIC(5,2),
    max_temp      NUMERIC(5,2),
    rainfall      NUMERIC(6,2),
    hr1_max_rain  NUMERIC(6,2),
    sunshine      NUMERIC(5,2),
    snowfall      NUMERIC(6,2),
    humidity      NUMERIC(5,2),
    wind_speed    NUMERIC(5,2),
    max_wind      NUMERIC(5,2),
    max_ins_wind  NUMERIC(5,2),
    PRIMARY KEY (station_id, obs_date)
);

-- 6. 예측 결과 (AI 배치가 적재)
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
-- 초기 데이터: 기상 관측소 30곳 (asos_daily.csv 기준)
-- 시도 이름은 정산정보 산지 정규화 이름과 같게 맞춤.
-- 광주·전남 관측소는 정산정보가 '전남광주통합특별시'로 합쳐져 있어 동일하게 지정.
-- 산지 가중 날씨 계산용 시도 매핑이 팀 코드와 같은지 민영에게 확인할 것.
-- =====================================================
INSERT INTO weather_station (id, name, sido) VALUES
 (100,'대관령','강원특별자치도'), (101,'춘천','강원특별자치도'), (105,'강릉','강원특별자치도'),
 (108,'서울','서울특별시'),     (114,'원주','강원특별자치도'), (119,'수원','경기도'),
 (129,'서산','충청남도'),       (131,'청주','충청북도'),       (136,'안동','경상북도'),
 (143,'대구','대구광역시'),     (146,'전주','전북특별자치도'), (155,'창원','경상남도'),
 (156,'광주','전남광주통합특별시'), (165,'목포','전남광주통합특별시'), (174,'순천','전남광주통합특별시'),
 (184,'제주','제주특별자치도'), (188,'성산','제주특별자치도'), (189,'서귀포','제주특별자치도'),
 (192,'진주','경상남도'),       (203,'이천','경기도'),         (216,'태백','강원특별자치도'),
 (221,'제천','충청북도'),       (232,'천안','충청남도'),       (236,'부여','충청남도'),
 (245,'정읍','전북특별자치도'), (261,'해남','전남광주통합특별시'), (262,'고흥','전남광주통합특별시'),
 (278,'의성','경상북도'),       (281,'영천','경상북도'),       (288,'밀양','경상남도');

-- =====================================================
-- COMMENT (테이블·컬럼 설명, DB에 저장되어 pgAdmin/DBeaver에서 보임)
-- =====================================================

-- 1. item
COMMENT ON TABLE  item IS '품목 마스터 (농산물 가격 시계열 = 예측 단위)';
COMMENT ON COLUMN item.id              IS '품목 PK (내부 ID)';
COMMENT ON COLUMN item.sid             IS '시계열 이름 "품목|품종" (예: 배추|제철, 사과|후지). 학습 표의 sid와 동일';
COMMENT ON COLUMN item.item_name       IS '품목명 (배추, 사과 ...)';
COMMENT ON COLUMN item.series          IS '품종·종류. 계절 품종을 이어붙인 배추·무는 "제철"';
COMMENT ON COLUMN item.category        IS '부류: 채소류/과일류/식량작물/특용작물';
COMMENT ON COLUMN item.unit            IS '소매 단위 (1포기, 1kg, 100g 등)';
COMMENT ON COLUMN item.kamis_item_code IS 'KAMIS 품목코드 (예: 배추 211). 새 데이터 수집·최신화에 사용';

-- 2. item_market_map
COMMENT ON TABLE  item_market_map IS '시계열 ↔ 가락시장 정산정보 대응표 (item_map_used.csv). 정산정보에 없는 품목은 행 없음';
COMMENT ON COLUMN item_market_map.item_id       IS 'item.id 참조';
COMMENT ON COLUMN item_market_map.market_mcls   IS '정산정보 중분류명 (예: 배추)';
COMMENT ON COLUMN item_market_map.scls_keywords IS '정산정보 소분류 필터 키워드. NULL이면 중분류 전체';
COMMENT ON COLUMN item_market_map.map_method    IS '연결 방식 (이름 같음 / 수동 규칙 / 소분류 자동 등)';

-- 3. price_daily
COMMENT ON TABLE  price_daily IS '품목(시계열)별 일별 가격. KAMIS 원본의 중복 제거 후 시계열 단위로 정리한 값';
COMMENT ON COLUMN price_daily.item_id         IS 'item.id 참조';
COMMENT ON COLUMN price_daily.price_date      IS '가격 기준일';
COMMENT ON COLUMN price_daily.retail_price    IS '소매가 (전국 평균, 원). 예측 대상값';
COMMENT ON COLUMN price_daily.wholesale_price IS '도매가 (도매 단위 그대로, 예: 배추 10kg). 소매가와 단위가 다름. 결측은 NULL';
COMMENT ON COLUMN price_daily.kind_used       IS '그날 실제로 쓴 KAMIS 품종 (배추·무는 봄/고랭지/가을/월동 중 하나)';

-- 5. weather_station / weather_daily
COMMENT ON TABLE  weather_station IS '기상청 ASOS 관측소 (주산지 중심 30곳)';
COMMENT ON COLUMN weather_station.id   IS 'ASOS 지점번호';
COMMENT ON COLUMN weather_station.name IS '관측소명';
COMMENT ON COLUMN weather_station.sido IS '관측소 소재 시·도 (산지와 연결하는 키)';

COMMENT ON TABLE  weather_daily IS '관측소별 일별 날씨 (기상청 ASOS, 2006~)';
COMMENT ON COLUMN weather_daily.station_id   IS 'weather_station.id 참조';
COMMENT ON COLUMN weather_daily.obs_date     IS '관측일';
COMMENT ON COLUMN weather_daily.avg_temp     IS '평균기온 (℃) [avgTa]';
COMMENT ON COLUMN weather_daily.min_temp     IS '최저기온 (℃) [minTa]';
COMMENT ON COLUMN weather_daily.max_temp     IS '최고기온 (℃) [maxTa]';
COMMENT ON COLUMN weather_daily.rainfall     IS '일 강수량 (mm) [sumRn]. 강수 없는 날은 원본에서 공란인 경우가 많음';
COMMENT ON COLUMN weather_daily.hr1_max_rain IS '1시간 최다 강수량 (mm) [hr1MaxRn]';
COMMENT ON COLUMN weather_daily.sunshine     IS '일조시간 (hr) [sumSsHr]';
COMMENT ON COLUMN weather_daily.snowfall     IS '일 신적설 (cm) [ddMes]. 대부분 공란';
COMMENT ON COLUMN weather_daily.humidity     IS '평균 상대습도 (%) [avgRhm]';
COMMENT ON COLUMN weather_daily.wind_speed   IS '평균 풍속 (m/s) [avgWs]';
COMMENT ON COLUMN weather_daily.max_wind     IS '최대 풍속 (m/s) [maxWs]. 태풍·강풍 피처용';
COMMENT ON COLUMN weather_daily.max_ins_wind IS '최대 순간 풍속 (m/s) [maxInsWs]. 태풍·강풍 피처용';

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
