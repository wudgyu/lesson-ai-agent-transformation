package com.example.batch;

import java.util.List;
import java.util.concurrent.ConcurrentHashMap;

public class ReportLoader {

    // BUG: never evicted; the key space grows with every report id.
    private static final ConcurrentHashMap<String, byte[]> CACHE = new ConcurrentHashMap<>();

    public void loadAll(List<Report> reports) {
        for (Report report : reports) {
            byte[] payload = render(report);
            CACHE.put(report.getId(), payload);
        }
    }

    private byte[] render(Report report) {
        return report.toBytes();
    }
}
