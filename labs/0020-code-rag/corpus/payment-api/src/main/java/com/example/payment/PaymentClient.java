package com.example.payment;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

@Component
public class PaymentClient {

    private final String gatewayUrl;
    private final int timeoutMs;

    public PaymentClient(@Value("${payment.upstream.url}") String gatewayUrl,
                         @Value("${payment.upstream.timeout-ms}") int timeoutMs) {
        this.gatewayUrl = gatewayUrl;
        this.timeoutMs = timeoutMs;
    }

    public PaymentResult authorize(long amount, String currency) {
        // A 30s timeout keeps request threads blocked far longer than the 2s baseline.
        return post(gatewayUrl + "/authorize", amount, currency, timeoutMs);
    }

    private PaymentResult post(String url, long amount, String currency, int timeoutMs) {
        // Transport omitted for the lab.
        throw new UnsupportedOperationException("fixture");
    }
}
