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
    // Values from main/frontend-v2/src/marketData.js, for months 2 and 3.
    private static final Map<String, List<ExampleForecast>> MONTH_EXAMPLES = Map.of(
        "cabbage", List.of(new ExampleForecast(23104, 21547, 24661, 10), new ExampleForecast(21267, 19257, 23277, 10)),
        "radish", List.of(new ExampleForecast(24581, 23250, 25912, 20), new ExampleForecast(25431, 23714, 27148, 20)),
        "onion", List.of(new ExampleForecast(18512, 17366, 19658, 15), new ExampleForecast(17918, 16440, 19396, 15))
    );

    private static final List<DemoProduct> DEMO_PRODUCTS = List.of(
        new DemoProduct("pork", "돼지", 1, 5240, 1.2, .06),
        new DemoProduct("chicken", "닭", 1, 2980, -.8, -.03),
        new DemoProduct("beef", "소", 1, 19600, .4, .03),
        new DemoProduct("mackerel", "고등어", 10, 48000, -2.6, -.07),
        new DemoProduct("squid", "오징어", 8, 112000, 3.3, .1),
        new DemoProduct("flatfish", "광어", 1, 17500, 1.9, .05)
    );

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
        List<Product> displayProducts = new ArrayList<>(products);
        if (asOf != null) {
            for (DemoProduct demo : DEMO_PRODUCTS) {
                displayProducts.add(new Product(demo.id(), demo.name(), demo.kg(),
                    BigDecimal.valueOf(demo.price()), BigDecimal.valueOf(demo.change()),
                    asOf, Map.of(
                        "day", demoSeries(demo, asOf, 1, 14, 7, 1),
                        "week", demoSeries(demo, asOf, 7, 8, 4, 1.23),
                        "month", demoSeries(demo, asOf, 0, 6, 3, 1.48))));
            }
        }
        return new Dashboard(asOf, displayProducts, "KAMIS 도매가 (원/kg) · 축산·수산과 농산 월별 2·3개월는 예시 데이터");
    }

    // Same sample series as main/frontend-v2/src/marketData.js, anchored to the dashboard date.
    private static Series demoSeries(DemoProduct demo, LocalDate asOf, int stepDays,
                                     int historyCount, int forecastCount, double trendFactor) {
        List<PricePoint> history = new ArrayList<>();
        for (int index = 0; index < historyCount; index++) {
            int offset = index - historyCount + 1;
            double movement = Math.sin(index * 1.72) * .022 + Math.cos(index * .68) * .037;
            double price = offset == 0 ? demo.price() : offset == -1 && stepDays == 1
                ? demo.price() / (1 + demo.change() / 100)
                : demo.price() * (1 + movement + (double) offset / historyCount
                    * (demo.trend() < 0 ? -.105 : .08));
            history.add(new PricePoint(demoDate(asOf, offset, stepDays), BigDecimal.valueOf(Math.round(price))));
        }
        List<ForecastPoint> forecast = new ArrayList<>();
        for (int index = 0; index < forecastCount; index++) {
            double progress = (double) (index + 1) / forecastCount;
            long price = Math.round(demo.price() * (1 + demo.trend() * progress * trendFactor
                + Math.sin(index * 1.3) * .014));
            double range = demo.price() * (.025 + .052 * progress);
            forecast.add(new ForecastPoint(demoDate(asOf, index + 1, stepDays),
                BigDecimal.valueOf(price), BigDecimal.valueOf(Math.round(price - range)),
                BigDecimal.valueOf(Math.round(price + range)), null, null));
        }
        return new Series(history, forecast);
    }

    private static LocalDate demoDate(LocalDate asOf, int offset, int stepDays) {
        return stepDays == 0 ? asOf.plusMonths(offset) : asOf.plusDays((long) offset * stepDays);
    }

    private record DemoProduct(String id, String name, int kg, int price, double change, double trend) {}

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
        List<ForecastPoint> monthForecast = new ArrayList<>(
            forecast.stream().filter(point -> point.horizonDays() == 28).toList());
        if (!monthForecast.isEmpty()) {
            ForecastPoint firstMonth = monthForecast.get(0);
            List<ExampleForecast> examples = MONTH_EXAMPLES.get(commodity.id());
            for (int index = 0; index < examples.size(); index++) {
                ExampleForecast example = examples.get(index);
                LocalDate date = firstMonth.date().plusMonths(index + 1);
                monthForecast.add(new ForecastPoint(date, perKg(example.price(), example.kg()),
                    perKg(example.low(), example.kg()), perKg(example.high(), example.kg()),
                    null, null));
            }
        }
        Series month = new Series(sampleHistory(history, 28, 6), monthForecast);

        return new Product(commodity.id(), commodity.name(), 1, latest.price(), change,
            latest.date(), Map.of("day", day, "week", week, "month", month));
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

    private static BigDecimal perKg(int price, int kg) {
        return BigDecimal.valueOf(price).divide(BigDecimal.valueOf(kg), 8, RoundingMode.HALF_UP);
    }

    private record ExampleForecast(int price, int low, int high, int kg) {}
    private record Commodity(long seriesId, String name, String id) {}
    public record PricePoint(LocalDate date, BigDecimal price) {}
    public record ForecastPoint(LocalDate date, BigDecimal price, BigDecimal low,
                                BigDecimal high, LocalDate baseDate, Integer horizonDays) {}
    public record Series(List<PricePoint> history, List<ForecastPoint> forecast) {}
    public record Product(String id, String name, int kg, BigDecimal price, BigDecimal change,
                          LocalDate actualDate, Map<String, Series> series) {}
    public record Dashboard(LocalDate asOf, List<Product> products, String source) {}
}
