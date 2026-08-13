# Authentication API 502 Errors (RB-002)

Owner: Engineering · Required clearance: 4 · Last reviewed: 2026-06-03

1. Check load-balancer upstream errors, auth-api replica count, readiness probes, recent deploy, CPU, and memory.
2. If replicas were OOM-killed, scale to the last known safe count and capture diagnostics before restart.
3. Roll back the newest deployment if errors correlate with it.
4. Verify login, token refresh, p95 latency, and 5xx rate for 15 minutes.

Never restart the database as an initial response to an auth-api 502.

