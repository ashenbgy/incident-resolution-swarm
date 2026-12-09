# Three-Minute Demonstration Script

## 0:00–0:25 — Architecture

Show the README diagram. Explain the CAG fast path, typed L1→L2→L3 state, three MCP domains, four memory tiers, and human approval boundary.

## 0:25–0:50 — CAG

Ask “How to reset VPN?” Show `cache_hit=true`, `agent_path=["CAG"]`, and low latency. Explain that reviewed frequent answers avoid the full graph.

## 0:50–1:30 — Full incident swarm

Report “Redis is out of memory and down on prod-cache-01” as `EMP-0010`. Show critical classification, metrics/log evidence, matching incident memory, `runbooks/redis-oom.md`, L1→L2→L3, and the approval-gated restart proposal. Then call `POST /v1/incidents/{session_id}/approve` as `EMP-0010` and show the restart executing and the `human_approval` trace.

## 1:30–1:50 — Safe fallback

Report “Something weird is happening.” Show that weak retrieval is rejected, no unrelated runbook is cited, and the system requests service, symptom, time, and impact before human escalation.

## 1:50–2:25 — Voice

Join the LiveKit room and say “The database is down.” Show the spoken investigation response. Start another report and interrupt the assistant. Display the `[interrupted]` stored fragment and `voice_pipeline` latency span.

## 2:25–2:45 — Observability

Open Langfuse and show CAG, agent, tool, routing, retry, latency, and cost observations. Open Qdrant and show the long-term, episodic, and procedural collections with S3 source URIs.

## 2:45–3:00 — Production

Open the ALB URL, ECS service with three running containers, last green GitHub Actions deployment, and SSM parameter names. Finish with the under-five-minute AHT goal.

