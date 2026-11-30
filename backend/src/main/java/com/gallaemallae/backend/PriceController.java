package com.gallaemallae.backend;

import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

@RestController
public class PriceController {

    @GetMapping("/api/items/{id}/prices")
    public List<PricePoint> getPrices(@PathVariable("id") String id) {
        if (!"cabbage".equals(id)) {
            throw new ResponseStatusException(
                HttpStatus.NOT_FOUND, "품목을 찾을 수 없습니다."
            );
        }

        return List.of(
            new PricePoint("2026-11-26", 4500),
            new PricePoint("2026-11-27", 4700)
        );
    }

    public record PricePoint(String date, int price) {}
}