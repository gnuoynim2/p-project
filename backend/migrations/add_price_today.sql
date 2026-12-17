BEGIN;

-- 당일 농산물 실제 가격
CREATE TABLE IF NOT EXISTS price_today (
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

CREATE INDEX IF NOT EXISTS idx_price_today_date
    ON price_today(date);

COMMIT;
