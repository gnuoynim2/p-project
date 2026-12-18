
from psycopg import sql


ALLOWED_TABLES = {
    "weather_station_daily": (
        "staging_weather",
        ("station_id", "obs_date")
    ),
    "weather_daily": (
        "staging_weather_region",
        ("region_group", "date")
    ),
    "katsale_daily": (
        "staging_katsale",
        ("date", "lcls", "mcls", "scls")
    ),
    "katsale_origin_daily": (
        "staging_katsale_origin",
        ("date", "lcls", "mcls", "region_group")
    ),
    "trade_item_daily": (
        "staging_trade_item",
        ("series_id", "trade_date")
    ),
    "trade_origin_daily": (
        "staging_trade_origin",
        ("lcls", "market_mcls", "trade_date", "origin_sido")
    )
}


def check_missing_rows(cur, table):

    if table not in ALLOWED_TABLES:
        raise ValueError(
            f"지원하지 않는 테이블: {table}"
        )

    staging, keys = ALLOWED_TABLES[table]

    nullable_keys = {
        "katsale_daily": {"lcls", "scls"},
        "katsale_origin_daily": {"lcls"}
    }.get(table, set())

    condition = sql.SQL(" AND ").join(
        sql.SQL(
            "t.{} IS NOT DISTINCT FROM s.{}"
            if key in nullable_keys
            else "t.{} = s.{}"
        ).format(
            sql.Identifier(key),
            sql.Identifier(key)
        )
        for key in keys
    )

    # 검사 중 다른 트랜잭션의 데이터 변경 방지
    cur.execute(
        sql.SQL(
            "LOCK TABLE {} "
            "IN SHARE ROW EXCLUSIVE MODE"
        ).format(sql.Identifier(table))
    )

    cur.execute(
        sql.SQL("SELECT COUNT(*) FROM {}").format(
            sql.Identifier(staging)
        )
    )

    staging_count = cur.fetchone()[0]

    if staging_count == 0:
        raise RuntimeError(
            f"{table}: 임시 테이블이 비어 있습니다."
        )

    query = sql.SQL("""
        SELECT COUNT(*)
        FROM {} t
        WHERE NOT EXISTS (
            SELECT 1
            FROM {} s
            WHERE {}
        )
    """).format(
        sql.Identifier(table),
        sql.Identifier(staging),
        condition
    )

    cur.execute(query)

    missing_count = cur.fetchone()[0]

    print(
        f"[SYNC] {table}: "
        f"최신 적재 대상 {staging_count:,}행"
    )

    print(
        f"[SYNC] {table}: "
        f"삭제 후보 {missing_count:,}행"
    )

    if missing_count > 0:

        key_columns = sql.SQL(", ").join(
            sql.SQL("t.{}").format(
                sql.Identifier(key)
            )
            for key in keys
        )

        sample_query = sql.SQL("""
            SELECT {}
            FROM {} t
            WHERE NOT EXISTS (
                SELECT 1
                FROM {} s
                WHERE {}
            )
            LIMIT 10
        """).format(
            key_columns,
            sql.Identifier(table),
            sql.Identifier(staging),
            condition
        )

        cur.execute(sample_query)

        for row in cur.fetchall():
            print(f"[SYNC] 삭제 후보: {row}")

        raise RuntimeError(
            f"{table}: 기존 데이터 "
            f"{missing_count:,}행 누락 감지. "
            "수동 검토 필요."
        )

    return missing_count
