package com.example.inventory;

import org.springframework.stereotype.Service;

import java.util.List;

@Service
public class InventoryService {

    private final InventoryRepository repository;

    public InventoryService(InventoryRepository repository) {
        this.repository = repository;
    }

    public List<StockRow> stockLevels(List<String> skus) {
        // BUG: one SELECT per SKU; a 500-SKU order becomes 500 queries.
        return skus.stream()
                .map(repository::findBySku)
                .flatMap(List::stream)
                .toList();
    }
}
