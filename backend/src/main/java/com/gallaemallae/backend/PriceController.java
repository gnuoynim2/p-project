package com.gallaemallae.backend;

import java.util.List;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class PriceController {

    private final JdbcTemplate jdbcTemplate;

    public PriceController(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @GetMapping("/api/items/{id}/prices")
    public List<PricePoint> getPrices(@PathVariable("id") long id) {
        return jdbcTemplate.query(
            """
            SELECT price_date, retail_price
            FROM price_daily
            WHERE item_id = ?
              AND retail_price IS NOT NULL
            ORDER BY price_date
            """,
            (row, rowNumber) -> new PricePoint(
                row.getString("price_date"),
                row.getInt("retail_price")
            ),
            id
        );
    }

    public record PricePoint(String date, int price) {}
}