package com.gallaemallae.backend;

import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

@RestController
public class ForecastController {

    @GetMapping("/api/items/{id}/forecast")
    public ForecastResponse getForecast(@PathVariable("id") String id) {
        if (!"cabbage".equals(id)) {
            throw new ResponseStatusException(
                HttpStatus.NOT_FOUND, "품목을 찾을 수 없습니다."
            );
        }

        return new ForecastResponse(
            true,
            id,
            "2026-11-27",
            "원/포기",
            List.of(
                new ForecastPoint(7, "2026-12-04", 4800, null, null),
                new ForecastPoint(14, "2026-12-11", 4900, null, null),
                new ForecastPoint(28, "2026-12-25", 5100, null, null)
            )
        );
    }

    @GetMapping("/api/scorecard")
    public Scorecard getScorecard() {
        return new Scorecard(true, "cabbage", 7, 8.2, 9.4, 100);
    }

    public record ForecastResponse(
        boolean mock,
        String itemId,
        String baseDate,
        String unit,
        List<ForecastPoint> forecasts
    ) {}

    public record ForecastPoint(
        int horizonDays,
        String targetDate,
        int predictedPrice,
        Integer lower,
        Integer upper
    ) {}

    public record Scorecard(
        boolean mock,
        String itemId,
        int horizonDays,
        double modelMapePercent,
        double baselineMapePercent,
        int sampleCount
    ) {}
}