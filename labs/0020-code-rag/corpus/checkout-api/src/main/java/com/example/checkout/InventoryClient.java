package com.example.checkout;

import org.springframework.stereotype.Component;
import org.springframework.web.client.RestTemplate;

@Component
public class InventoryClient {

    private final RestTemplate restTemplate;

    public InventoryClient(RestTemplate restTemplate) {
        this.restTemplate = restTemplate;
    }

    public StockLevel getStockLevel(String sku) {
        // No timeout override; inherits the shared client timeout.
        return restTemplate.getForObject(
                "http://inventory-api/api/stock/{sku}", StockLevel.class, sku);
    }

    public void reserve(String sku, int quantity) {
        restTemplate.postForObject(
                "http://inventory-api/api/reservations",
                new Reservation(sku, quantity),
                Void.class);
    }
}
