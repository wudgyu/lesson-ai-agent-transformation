package com.example.inventory;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

import java.util.List;

@Repository
public class InventoryRepository {

    private final JdbcTemplate jdbc;

    public InventoryRepository(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public List<StockRow> findBySku(String sku) {
        return jdbc.query("SELECT * FROM stock WHERE sku = ?",
                (rs, rowNum) -> new StockRow(rs.getString("sku"), rs.getInt("available")), sku);
    }
}
