# Runbook: Connection Pool Exhaustion

## Symptoms
- `HikariPool-1 - Connection is not available, request timed out after 30000ms`
- `active_connections` stays at the configured maximum
- request latency rises before 5xx appears

## Verify
1. Read `spring.datasource.hikari.maximum-pool-size` for the service.
2. Compare `active_connections` with the configured maximum.
3. Check `pg_stat_activity` / `SHOW PROCESSLIST` for long-running queries.
4. Confirm whether a deploy changed pool size or query shape.

## Mitigate
- Kill or bound the slow query; do not restart by reflex.
- If a leak is suspected, capture a heap dump before restarting.
- A restart requires approval and a rollback plan.
