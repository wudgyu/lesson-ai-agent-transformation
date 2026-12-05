# INC-2025-11-03: checkout-api 5xx burst

## Timeline
- 10:00 alert: 90% 5xx on checkout-api
- 10:02 on-call saw `HikariPool` timeout and `active_connections=10/10`
- 10:06 slow checkout query identified; pool size had been lowered in a config change

## Root cause
A configuration change reduced the Hikari pool from 20 to 10 while a slow query held connections.

## Follow-up
- Add a query-count assertion to checkout tests.
- Require review for datasource config changes.
