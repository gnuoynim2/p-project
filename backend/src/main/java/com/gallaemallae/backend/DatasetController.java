package com.gallaemallae.backend;

import com.fasterxml.jackson.annotation.JsonRawValue;
import java.util.List;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

@RestController
public class DatasetController {

    private final JdbcTemplate jdbc;

    public DatasetController(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @GetMapping("/api/datasets")
    public List<Dataset> getDatasets() {
        return jdbc.query(
            """
            SELECT path, row_count
            FROM archive_data.file
            WHERE kind = 'csv'
            ORDER BY path
            """,
            (row, index) -> new Dataset(
                row.getString("path"), row.getLong("row_count")
            )
        );
    }

    @GetMapping("/api/datasets/rows")
    public List<DatasetRow> getRows(
        @RequestParam("path") String path,
        @RequestParam(name = "after", defaultValue = "0") long after
    ) {
        if (after < 0) {
            throw new ResponseStatusException(
                HttpStatus.BAD_REQUEST, "after는 0 이상이어야 합니다."
            );
        }

        return jdbc.query(
            """
            SELECT row_number, data::text AS data
            FROM archive_data.csv_row
            WHERE path = ? AND row_number > ?
            ORDER BY row_number
            LIMIT 100
            """,
            (row, index) -> new DatasetRow(
                row.getLong("row_number"), row.getString("data")
            ),
            path, after
        );
    }

    public record Dataset(String path, long rowCount) {}

    public record DatasetRow(long rowNumber, @JsonRawValue String data) {}
}