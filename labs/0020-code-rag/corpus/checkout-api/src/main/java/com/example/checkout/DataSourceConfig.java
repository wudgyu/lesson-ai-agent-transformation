package com.example.checkout;

import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
public class DataSourceConfig {

    @Bean
    public HikariDataSource dataSource() {
        HikariConfig config = new HikariConfig();
        config.setJdbcUrl("jdbc:mysql://prod-db.internal:3306/checkout");
        config.setMaximumPoolSize(10);
        config.setConnectionTimeout(30_000);
        config.setLeakDetectionThreshold(60_000);
        return new HikariDataSource(config);
    }
}
