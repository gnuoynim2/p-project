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
