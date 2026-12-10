package com.gallaemallae.backend;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class DashboardController {
    private final JdbcTemplate jdbc;

    public DashboardController(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    // 화면에 보여 줄 품목: 최근 7일 안에 LIVE 예측(원/kg)이 있는 도매 시계열 전부.
    // 품목 이름을 코드에 적지 않으므로, AI 가 새 품목을 예측하면 자동으로 화면에 나온다.
    @GetMapping("/api/dashboard")
    public Dashboard dashboard() {
        List<Commodity> commodities = jdbc.query("""
            WITH live AS (
                SELECT series_id, max(base_date) AS base_date
                FROM public.prediction
                WHERE prediction_type = 'LIVE' AND price_unit = '원/kg'
                GROUP BY series_id
            ), newest AS (
                SELECT max(base_date) AS base_date FROM live
            ), item_count AS (
                SELECT item_name, count(*) AS n FROM public.series WHERE market = '도매' GROUP BY item_name
            )
            SELECT s.series_id, s.item_name, s.series_name, s.category, c.n AS series_per_item,
                   CASE s.sid
                       WHEN '배추|제철' THEN 'cabbage'
                       WHEN '무|제철' THEN 'radish'
                       WHEN '양파|양파' THEN 'onion'
                       ELSE 's' || s.series_id::text
                   END AS product_id
            FROM public.series s
            JOIN live l USING (series_id)
            JOIN item_count c USING (item_name)
            CROSS JOIN newest
            WHERE s.market = '도매' AND l.base_date >= newest.base_date - 7
            ORDER BY s.category, s.item_name, s.series_name
            """, (row, index) -> new Commodity(
                row.getLong("series_id"),
                displayName(row.getString("item_name"), row.getString("series_name"), row.getInt("series_per_item")),
                row.getString("product_id"),
                row.getString("category")));

        List<Product> products = commodities.stream()
            .map(this::loadProduct)
            .filter(Objects::nonNull)
            .toList();
        LocalDate asOf = products.stream().map(Product::actualDate)
            .max(LocalDate::compareTo).orElse(null);
        return new Dashboard(asOf, products, "KAMIS 도매가 (원/kg)");
    }

    // 품목 이름: 품종이 하나면 품목 이름만, 여러 개면 "품목 품종" (품종 앞의 품목 이름과 바깥 괄호는 뺌).
    // 예) 배추 / 사과 후지 / 깐마늘(국산) 남도 / 감자 수미(노지) / 풋고추 청양고추
    static String displayName(String item, String series, int seriesPerItem) {
        if (seriesPerItem <= 1 || series == null || series.isBlank() || series.equals(item)) {
            return item;
        }
        String base = item.replaceAll("\\(.*$", "");
        String rest = series.startsWith(base) ? series.substring(base.length()) : series;
        rest = rest.strip();
        if (rest.startsWith("(") && rest.endsWith(")") && rest.indexOf('(', 1) < 0) {
            rest = rest.substring(1, rest.length() - 1);
        }
        return rest.isEmpty() ? item : item + " " + rest;
    }

    private Product loadProduct(Commodity commodity) {
        List<PricePoint> history = jdbc.query("""
            SELECT date, price / NULLIF(kg, 0) AS price
            FROM (
                SELECT date, price,
                       substring(lower(replace(unit, ' ', '')),
                                 '^([0-9]+(?:[.][0-9]+)?)kg(?:[(].*[)])?$')::numeric AS kg
                FROM public.price_daily
                WHERE series_id = ? AND price > 0
            ) observed
            WHERE kg > 0
            ORDER BY date DESC
            LIMIT 200
            """, (row, index) -> new PricePoint(
                row.getObject("date", LocalDate.class), row.getBigDecimal("price")),
            commodity.seriesId());
        Collections.reverse(history);
        if (history.size() < 2) {
            return null;
        }

        PricePoint latest = history.get(history.size() - 1);
        PricePoint previous = history.get(history.size() - 2);
        BigDecimal change = latest.price().subtract(previous.price())
            .multiply(BigDecimal.valueOf(100))
            .divide(previous.price(), 2, RoundingMode.HALF_UP);

        List<ForecastPoint> forecast = jdbc.query("""
            WITH latest_batch AS (
                SELECT base_date, model
                FROM public.prediction
                WHERE series_id = ? AND prediction_type = 'LIVE' AND price_unit = '원/kg'
                ORDER BY base_date DESC NULLS LAST, created_at DESC NULLS LAST, model
                LIMIT 1
            )
            SELECT DISTINCT ON (p.target_date)
                   p.base_date, p.target_date, p.pred_price, p.pred_low80, p.pred_high80, p.horizon_days
            FROM public.prediction p
            JOIN latest_batch b ON p.base_date = b.base_date AND p.model = b.model
            WHERE p.series_id = ? AND p.prediction_type = 'LIVE' AND p.price_unit = '원/kg'
              AND p.horizon_days IN (1, 2, 3, 4, 5, 6, 7, 14, 21, 28)
              AND p.target_date > ?
              AND p.pred_low80 > 0 AND p.pred_price >= p.pred_low80
              AND p.pred_high80 >= p.pred_price
            ORDER BY p.target_date, p.created_at DESC NULLS LAST, p.horizon_days
            """, (row, index) -> new ForecastPoint(
                row.getObject("target_date", LocalDate.class), row.getBigDecimal("pred_price"),
                row.getBigDecimal("pred_low80"), row.getBigDecimal("pred_high80"),
                row.getObject("base_date", LocalDate.class), row.getInt("horizon_days")),
            commodity.seriesId(), commodity.seriesId(), latest.date());

        List<PricePoint> dailyHistory = history.subList(Math.max(0, history.size() - 30), history.size());
        Series day = new Series(dailyHistory,
            forecast.stream().filter(point -> point.horizonDays() <= 7).toList());
        Series week = new Series(sampleHistory(history, 7, 8),
            forecast.stream().filter(point -> point.horizonDays() % 7 == 0).toList());
        return new Product(commodity.id(), commodity.name(), commodity.category(), 1, latest.price(), change,
            latest.date(), Map.of("day", day, "week", week));
    }

    // Each sample is an observed daily price on or before its chart date threshold.
    private List<PricePoint> sampleHistory(List<PricePoint> history, int stepDays, int maxPoints) {
        List<PricePoint> samples = new ArrayList<>();
        LocalDate threshold = history.get(history.size() - 1).date();
        for (int i = history.size() - 1; i >= 0 && samples.size() < maxPoints; i--) {
            PricePoint point = history.get(i);
            if (!point.date().isAfter(threshold)) {
                samples.add(point);
                threshold = point.date().minusDays(stepDays);
            }
        }
        Collections.reverse(samples);
        return samples;
    }

    private record Commodity(long seriesId, String name, String id, String category) {}
    public record PricePoint(LocalDate date, BigDecimal price) {}
    public record ForecastPoint(LocalDate date, BigDecimal price, BigDecimal low,
                                BigDecimal high, LocalDate baseDate, Integer horizonDays) {}
    public record Series(List<PricePoint> history, List<ForecastPoint> forecast) {}
    public record Product(String id, String name, String category, int kg, BigDecimal price, BigDecimal change,
                          LocalDate actualDate, Map<String, Series> series) {}
    public record Dashboard(LocalDate asOf, List<Product> products, String source) {}
}
