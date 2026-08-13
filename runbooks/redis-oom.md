# Redis Out of Memory (RB-001)

Owner: DevOps · Required clearance: 4 · Last reviewed: 2026-06-03

## Detection

- Confirm `redis-cluster` is degraded/offline and inspect `used_memory`, `maxmemory`, evictions, and host memory.
- Correlate OOM-killer logs. Do not restart based only on a user report.

## Remediation

1. Page the incident commander and announce the change.
2. If a replica is healthy, fail traffic over first.
3. Snapshot Redis when memory pressure permits.
4. Set an approved `maxmemory` and `allkeys-lru` policy.
5. Restart only the failed node, verify replication, latency, and error rate.

## Rollback and verification

Restore the prior config if latency/errors rise. Verify for 15 minutes and create a capacity action. This runbook is supported by supplied incident-history records INC-00192, INC-00221, and INC-00262.

