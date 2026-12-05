package com.example.payment;

import org.springframework.stereotype.Service;

@Service
public class PaymentService {

    private final PaymentClient paymentClient;

    public PaymentService(PaymentClient paymentClient) {
        this.paymentClient = paymentClient;
    }

    public PaymentResult charge(PaymentRequest request) {
        // The gateway URL comes from configuration; a bad environment value sends traffic to staging.
        return paymentClient.authorize(request.getAmount(), request.getCurrency());
    }
}
