package com.example.order;

import com.example.inventory.InventoryClient;
import org.springframework.stereotype.Service;

@Service
public class OrderService {

    private final InventoryClient inventoryClient;

    public OrderService(InventoryClient inventoryClient) {
        this.inventoryClient = inventoryClient;
    }

    public Order placeOrder(OrderRequest request) {
        // Compiled against 2.1 but the runtime classpath also contains 1.8.
        inventoryClient.reserve(request.getSku(), request.getQuantity());
        return Order.accepted(request);
    }
}
