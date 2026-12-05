package com.example.search;

import org.springframework.stereotype.Service;

import java.util.List;

@Service
public class SearchService {

    private final RankingClient rankingClient;

    public SearchService(RankingClient rankingClient) {
        this.rankingClient = rankingClient;
    }

    public List<RankedItem> search(String query) {
        List<SearchHit> hits = List.of();
        return rankingClient.rank(query, hits);
    }
}
