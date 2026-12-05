package com.example.checkout;

import com.example.inventory.InventoryClient;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.List;

@Service
public class CheckoutService {

    private final InventoryClient inventoryClient;
    private final OrderRepository orderRepository;

    public CheckoutService(InventoryClient inventoryClient, OrderRepository orderRepository) {
        this.inventoryClient = inventoryClient;
        this.orderRepository = orderRepository;
    }

    public CheckoutResponse checkout(CheckoutRequest request) {
        List<CheckoutLine> lines = new ArrayList<>();
        // BUG: one remote call per line; large carts turn into hundreds of calls.
        for (CartItem item : request.getItems()) {
            StockLevel stock = inventoryClient.getStockLevel(item.getSku());
            lines.add(new CheckoutLine(item.getSku(), stock.getAvailable()));
        }
        orderRepository.save(request.toOrder(lines));
        return new CheckoutResponse("accepted", lines);
    }

    public OrderView findOrder(String id) {
        return orderRepository.findById(id)
                .map(OrderView::from)
                .orElseThrow(() -> new OrderNotFoundException(id));
    }
}
