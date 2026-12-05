package com.example.search;

import org.springframework.stereotype.Component;

import java.util.List;

@Component
public class RankingClient {

    private final RankingHttpClient http;

    public RankingClient(RankingHttpClient http) {
        this.http = http;
    }

    public List<RankedItem> rank(String query, List<SearchHit> hits) {
        // No fallback and a 5s timeout: when ranking degrades, search waits with it.
        return http.post("/rank", new RankRequest(query, hits), 5000);
    }
}
