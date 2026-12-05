package com.example.homepage;

import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;

import java.time.Duration;

@Service
public class HomepageCacheService {

    private static final Duration TTL = Duration.ofSeconds(300);
    private static final String KEY = "homepage:feed";

    private final StringRedisTemplate redis;
    private final FeedRepository feedRepository;

    public HomepageCacheService(StringRedisTemplate redis, FeedRepository feedRepository) {
        this.redis = redis;
        this.feedRepository = feedRepository;
    }

    public String loadHomepage() {
        String cached = redis.opsForValue().get(KEY);
        if (cached != null) {
            return cached;
        }
        // BUG: no single-flight lock and a fixed TTL; every instance rebuilds at once.
        String feed = feedRepository.buildFeed();
        redis.opsForValue().set(KEY, feed, TTL);
        return feed;
    }
}
