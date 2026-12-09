package com.gallaemallae.backend;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDate;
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

    @GetMapping("/api/dashboard")
    public Dashboard dashboard() {
        List<Commodity> commodities = jdbc.query("""
            SELECT series_id, item_name, CASE sid
                WHEN '배추|제철' THEN 'cabbage'
                WHEN '무|제철' THEN 'radish'
                WHEN '양파|양파' THEN 'onion'
            END AS product_id
            FROM public.series
            WHERE market = '도매' AND sid IN ('배추|제철', '무|제철', '양파|양파')
            ORDER BY CASE sid WHEN '배추|제철' THEN 1 WHEN '무|제철' THEN 2 ELSE 3 END
            """, (row, index) -> new Commodity(
                row.getLong("series_id"), row.getString("item_name"), row.getString("product_id")));

        List<Product> products = commodities.stream()
            .map(this::loadProduct)
            .filter(Objects::nonNull)
            .toList();
        LocalDate asOf = products.stream().map(Product::actualDate)
            .max(LocalDate::compareTo).orElse(null);
        return new Dashboard(asOf, products, "KAMIS 도매가 (원/kg)");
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
            LIMIT 30
            """, (row, index) -> new PricePoint(
                row.getObject("date", LocalDate.class), row.getBigDecimal("price")),
            commodity.seriesId());
        java.util.Collections.reverse(history);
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
                   p.base_date, p.target_date, p.pred_price, p.pred_low80, p.pred_high80
            FROM public.prediction p
            JOIN latest_batch b ON p.base_date = b.base_date AND p.model = b.model
            WHERE p.series_id = ? AND p.prediction_type = 'LIVE' AND p.price_unit = '원/kg'
              AND p.horizon_days BETWEEN 1 AND 7 AND p.target_date > ?
              AND p.pred_low80 > 0 AND p.pred_price >= p.pred_low80
              AND p.pred_high80 >= p.pred_price
            ORDER BY p.target_date, p.created_at DESC NULLS LAST, p.horizon_days
            """, (row, index) -> new ForecastPoint(
                row.getObject("target_date", LocalDate.class), row.getBigDecimal("pred_price"),
                row.getBigDecimal("pred_low80"), row.getBigDecimal("pred_high80"),
                row.getObject("base_date", LocalDate.class)),
            commodity.seriesId(), commodity.seriesId(), latest.date());

        return new Product(commodity.id(), commodity.name(), 1, latest.price(), change,
            latest.date(), Map.of("day", new Series(history, forecast)));
    }

    private record Commodity(long seriesId, String name, String id) {}
    public record PricePoint(LocalDate date, BigDecimal price) {}
    public record ForecastPoint(LocalDate date, BigDecimal price, BigDecimal low,
                                BigDecimal high, LocalDate baseDate) {}
    public record Series(List<PricePoint> history, List<ForecastPoint> forecast) {}
    public record Product(String id, String name, int kg, BigDecimal price, BigDecimal change,
                          LocalDate actualDate, Map<String, Series> series) {}
    public record Dashboard(LocalDate asOf, List<Product> products, String source) {}
}
