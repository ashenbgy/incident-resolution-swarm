# Service Degradation and High Latency (RB-003)

Owner: SRE · Required clearance: 3 · Last reviewed: 2026-06-03

1. Establish scope and compare p50/p95/p99 latency, error rate, saturation, and traffic.
2. Check recent deploys and downstream dependencies.
3. For connection-pool exhaustion, increase limits only inside capacity boundaries and restart the pooler, not the database.
4. For cache-hit collapse, warm the cache in bounded batches and protect the database with rate limits.
5. Confirm recovery against the service objective and retain evidence in the incident.

