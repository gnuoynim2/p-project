package com.gallaemallae.backend;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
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
                FROM (
                    SELECT date, price, unit
                    FROM public.price_daily
                    WHERE series_id = ?

                    UNION ALL

                    SELECT t.date, t.price, t.unit
                    FROM public.price_today t
                    WHERE t.series_id = ?
                      AND t.date <= (
                          CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Seoul'
                      )::date
                      AND NOT EXISTS (
                          SELECT 1
                          FROM public.price_daily d
                          WHERE d.series_id = t.series_id
                            AND d.date = t.date
                      )
                ) combined
                WHERE price > 0
            ) observed
            WHERE kg > 0
            ORDER BY date DESC
            LIMIT 200
            """, (row, index) -> new PricePoint(
                row.getObject("date", LocalDate.class), row.getBigDecimal("price")),
            commodity.seriesId(), commodity.seriesId());
        Collections.reverse(history);
        if (history.size() < 2) {
            return null;
        }

        PricePoint latest = history.get(history.size() - 1);
        PricePoint previous = history.get(history.size() - 2);
        BigDecimal change = latest.price().subtract(previous.price())
            .multiply(BigDecimal.valueOf(100))
            .divide(previous.price(), 2, RoundingMode.HALF_UP);

        Map<Integer, ReasonSet> reasons = loadReasons(commodity.seriesId());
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
            """, (row, index) -> {
                int horizon = row.getInt("horizon_days");
                ReasonSet why = reasons.getOrDefault(horizon, ReasonSet.NONE);
                return new ForecastPoint(
                    row.getObject("target_date", LocalDate.class), row.getBigDecimal("pred_price"),
                    row.getBigDecimal("pred_low80"), row.getBigDecimal("pred_high80"),
                    row.getObject("base_date", LocalDate.class), horizon, why.reasons(), why.note());
            },
            commodity.seriesId(), commodity.seriesId(), latest.date());

        List<PricePoint> dailyHistory = history.subList(Math.max(0, history.size() - 30), history.size());
        Series day = new Series(dailyHistory,
            forecast.stream().filter(point -> point.horizonDays() <= 7).toList());
        Series week = new Series(sampleHistory(history, 7, 8),
            forecast.stream().filter(point -> point.horizonDays() % 7 == 0).toList());
        return new Product(commodity.id(), commodity.name(), commodity.category(), 1, latest.price(), change,
            latest.date(), Map.of("day", day, "week", week));
    }

    // 예측 이유(SHAP): AI 가 forecast_factor 에 넣은 요인별 기여도(%p)로 기간마다 상위 3개를 고른다.
    // 같은 LIVE 묶음(가장 최근 기준일·모델)의 행만 쓴다. 규칙은 data/ 의 예측이유_화면표시안 과 같다.
    //  - '기본값'(모든 품목 공통)과 '기타'는 뺀다. 나머지를 |기여도| 큰 순으로 3개.
    //  - 예상 변화(13개 합)와 모든 요인이 ±0.3 안이면 이유 없이 note = "flat" (화면: 큰 변화 요인 없이 보합 예상)
    //  - 이유는 있지만 예상 변화가 ±0.3 안이면 note = "mixed" (화면: 오르는 요인과 내리는 요인이 맞서 거의 보합)
    private Map<Integer, ReasonSet> loadReasons(long seriesId) {
        Map<Integer, List<FactorRow>> byHorizon = new HashMap<>();
        jdbc.query("""
            WITH latest_batch AS (
                SELECT base_date, model
                FROM public.prediction
                WHERE series_id = ? AND prediction_type = 'LIVE' AND price_unit = '원/kg'
                ORDER BY base_date DESC NULLS LAST, created_at DESC NULLS LAST, model
                LIMIT 1
            )
            SELECT f.horizon_days, f.factor_name, f.contribution, f.factor_value
            FROM public.forecast_factor f
            JOIN latest_batch b ON f.base_date = b.base_date AND f.model = b.model
            WHERE f.series_id = ? AND f.prediction_type = 'LIVE'
            """, row -> {
                byHorizon.computeIfAbsent(row.getInt("horizon_days"), h -> new ArrayList<>())
                    .add(new FactorRow(row.getString("factor_name"), row.getDouble("contribution"),
                        row.getObject("factor_value") == null ? null : row.getDouble("factor_value")));
            }, seriesId, seriesId);

        Map<Integer, ReasonSet> result = new HashMap<>();
        byHorizon.forEach((horizon, rows) -> {
            double total = rows.stream().mapToDouble(FactorRow::contribution).sum();
            List<FactorRow> shown = rows.stream()
                .filter(r -> !r.name().equals("기본값") && !r.name().equals("기타"))
                .sorted((a, b) -> Double.compare(Math.abs(b.contribution()), Math.abs(a.contribution())))
                .toList();
            double biggest = shown.isEmpty() ? 0 : Math.abs(shown.get(0).contribution());
            if (Math.abs(total) < 0.3 && biggest < 0.3) {
                result.put(horizon, new ReasonSet(List.of(), "flat"));
                return;
            }
            List<Reason> top = shown.stream().limit(3).map(r -> new Reason(r.name(), reasonText(r.name(), r.value()),
                BigDecimal.valueOf(r.contribution()).setScale(2, RoundingMode.HALF_UP))).toList();
            result.put(horizon, new ReasonSet(top, Math.abs(total) < 0.3 ? "mixed" : null));
        });
        return result;
    }

    // 요인 이름 + 대표값 → 화면 문장. 값이 없으면 앞부분만.
    static String reasonText(String factor, Double v) {
        boolean has = v != null && Double.isFinite(v);
        return switch (factor) {
            case "도매가 최근 흐름" -> has ? "최근 7일 도매가 " + signed(v, 1) + "%" : "최근 도매가 흐름";
            case "작년 같은 때 대비" -> has ? "작년 이맘때보다 " + signed(v, 0) + "%" : "작년 같은 때 가격";
            case "소매가 흐름" -> has ? "소매가 최근 7일 " + signed(v, 1) + "%" : "소매가 흐름";
            case "가락시장 반입량" -> has ? "가락시장 반입량 최근 7일 " + signed(v, 0) + "%" : "가락시장 반입량";
            case "가락시장 경락 단가" -> has ? "경락 단가 최근 7일 " + signed(v, 1) + "%" : "가락시장 경락 단가";
            case "산지 쏠림" -> has ? "주산지 한 곳 비중 " + Math.round(v) + "%" : "주산지 쏠림";
            case "산지 날씨" -> has ? "산지 기온 평년보다 " + signed(v, 1) + "℃" : "산지 날씨";
            case "전국 날씨" -> has ? "전국 기온 평년보다 " + signed(v, 1) + "℃" : "전국 날씨";
            case "명절·김장" -> has ? "명절까지 " + Math.round(v) + "일" : "명절·김장철";
            case "계절·요일" -> "이맘때 계절 흐름";
            case "짝 품목 가격" -> "국산·수입 짝 품목 가격";
            case "품목 고유 성향" -> "이 품목의 평소 움직임";
            default -> factor;
        };
    }

    static String signed(double v, int digits) {
        String body = String.format(java.util.Locale.ROOT, "%." + digits + "f", Math.abs(v));
        if (Double.parseDouble(body) == 0) return body;
        return (v > 0 ? "+" : "−") + body;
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
                                BigDecimal high, LocalDate baseDate, Integer horizonDays,
                                List<Reason> reasons, String reasonNote) {}
    // factor: AI 요인 이름 · text: 화면 문장 · contribution: 예측을 몇 %p 올리거나(+) 내렸는지(−)
    public record Reason(String factor, String text, BigDecimal contribution) {}
    private record ReasonSet(List<Reason> reasons, String note) {
        static final ReasonSet NONE = new ReasonSet(null, null);
    }
    private record FactorRow(String name, double contribution, Double value) {}
    public record Series(List<PricePoint> history, List<ForecastPoint> forecast) {}
    public record Product(String id, String name, String category, int kg, BigDecimal price, BigDecimal change,
                          LocalDate actualDate, Map<String, Series> series) {}
    public record Dashboard(LocalDate asOf, List<Product> products, String source) {}
}
