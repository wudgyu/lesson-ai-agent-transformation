package com.example.report;

import org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor;
import org.springframework.stereotype.Service;

import java.util.List;
import java.util.concurrent.CompletableFuture;

@Service
public class ReportService {

    private final ThreadPoolTaskExecutor reportExecutor;

    public ReportService(ThreadPoolTaskExecutor reportExecutor) {
        this.reportExecutor = reportExecutor;
    }

    public List<CompletableFuture<Report>> generateAll(List<ReportRequest> requests) {
        return requests.stream()
                .map(request -> CompletableFuture.supplyAsync(
                        () -> generate(request), reportExecutor))
                .toList();
    }

    private Report generate(ReportRequest request) {
        // Slow aggregation; submitted tasks can fill the bounded queue.
        return new Report(request.id(), request.rows());
    }
}
