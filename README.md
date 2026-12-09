# Zuu Crew Enterprise Incident Resolution Swarm

This repository implements the complete software deliverable described in the final-hackathon brief: automatic four-class triage, an explicit L1 → L2 → L3 support swarm, isolated ticketing/observability/action tools, procedural and episodic memory, CAG fast paths, source-cited runbook retrieval, a LiveKit-ready voice path, Langfuse-compatible traces, and AWS ECS deployment assets.

The service is intentionally useful without external credentials. SQLite, JSONL memory, lexical retrieval, local traces, and mock operations provide a deterministic demo/test mode. S3, Qdrant, Langfuse, LiveKit, and model credentials activate production integrations without changing the agent contract.

## Deployment

- Repository: [ashenbgy/finalhackathon](https://github.com/ashenbgy/finalhackathon)

The service was deployed to ECS Fargate behind an internet-facing Application Load Balancer in `ap-south-1`; that deployment has since been taken down. One task contains the API, idempotent memory worker, and LiveKit voice worker; secrets are resolved from SSM Parameter Store at task startup. See `docs/deployment.md` to redeploy.

## Architecture

```mermaid
flowchart LR
  U[Chat / Voice] --> C{CAG hit?}
  C -->|yes| F[Tier-1 response]
  C -->|no| L1[L1 triage]
  L1 --> L2[L2 investigator]
  L2 --> TM[Ticketing MCP]
  L2 --> OM[Observability MCP]
  L2 --> L3[L3 resolution]
  L3 --> R[(Runbooks + procedural memory)]
  L3 --> AM[Action MCP approval gate]
  L1 & L2 & L3 --> LF[Local traces / Langfuse]
  S3[(S3 transcripts)] --> D[Distillation worker]
  D --> R
  D --> C
```

The L1 → L2 → L3 chain is compiled as a LangGraph `StateGraph` (`app/langgraph_workflow.py`); if LangGraph is not installed, the orchestrator runs the same topology with a built-in sequential runner. `IncidentGraphState` is the explicit schema exchanged between specialists. Each tool attempt is bounded to three retries. Ambiguous input, weak retrieval matches, and failed tools escalate to a human. Critical changes are allowlisted, require clearance 4, and require explicit human approval. Automatic remediation is disabled: L3 records the proposed restart, and an engineer executes it through the approval endpoint.

## Quick start

```bash
cp .env.example .env
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
python -m scripts.init_db
uvicorn app.api:app --reload
```

Send an incident:

```bash
curl -s http://localhost:8000/v1/incidents \
  -H 'content-type: application/json' \
  -d '{"message":"Redis is out of memory on prod-cache-01","employee_id":"EMP-0010"}'
```

For a zero-host-setup launch, copy `.env.example` to `.env` and run `docker compose up --build`. API documentation is available at `http://localhost:8000/docs`.

Approve the proposed mock restart for that session (needs `ALLOW_REMEDIATION=true` and an approver with clearance 4; the approver's clearance is read from the employee table):

```bash
curl -s http://localhost:8000/v1/incidents/SESSION_ID/approve \
  -H 'content-type: application/json' \
  -d '{"employee_id":"EMP-0010"}'
```

The endpoint only runs the action L3 proposed for that session, runs it once, and traces it as `human_approval`. It has no authentication, like the rest of the API, so put SSO or JWT in front of it before exposing it publicly.

Shortcuts once the environment is installed: `make init`, `make run`, `make test`, `make compose`.

## Data pipeline

The brief requires runtime ingestion from S3. First upload the provided JSON files:

```bash
python -m scripts.upload_transcripts --bucket YOUR_BUCKET --region ap-south-1
python -m scripts.distill_memory --bucket YOUR_BUCKET --region ap-south-1
```

The uploader uses SHA-256 metadata for idempotence. The distiller pages S3 directly, uses typed GPT-4o-mini output to extract problem/root-cause/resolution records, and retries model failures at most three times. Durable Qdrant checkpoints skip unchanged S3 object versions before download or model use. It writes procedural records and long-term aggregates to Qdrant, retains exact S3 source URIs, and publishes reviewed CAG questions to a shared Qdrant collection used by every API and worker container. The local lexical store implements the same interface for offline operation.

## MCP and voice

The three independent MCP processes are in `app/mcp/` and can be run with `python -m app.mcp.ticketing_server` (or `observability_server` / `action_server`). Verify all registered tools with `python -m scripts.smoke_mcp`. Separation prevents diagnostics from silently acquiring mutation permission.

The runnable LiveKit `AgentServer` uses `gpt-4o-mini-transcribe` STT and `tts-1`. A configured `gpt-4o-mini` capability satisfies LiveKit's generation gate, while the overridden node returns the deterministic swarm response without invoking that chat model. It accepts interruptions, measures `voice_pipeline` latency, and stores LiveKit's actual playout transcript. Interrupted assistant messages are tagged `[interrupted]`; unsaid generated text is never saved.

Test the voice pipeline locally with a microphone:

```bash
python -m app.voice console
```

After adding LiveKit credentials, run the room worker with `python -m app.voice dev` locally or `python -m app.voice start` in ECS.

## Observability and cost

Every CAG lookup, agent hop, routing decision, MCP-style tool result, retry count, and latency is written under `memory_store/traces/<session>.json`. Supplying Langfuse keys exports agent and tool observations. The Langfuse OpenAI wrapper records GPT-4o-mini distillation usage and cost. CAG and deterministic routing incur no model-token cost. No secret is committed: production task secrets are loaded from SSM Parameter Store.

## Verification and deployment

```bash
python -m unittest discover -v
ruff check app scripts tests
docker build -t zuucrew-incident-swarm .
```

The tests cover full specialist routing, Redis OOM runbook citation, CAG short-circuiting, graceful ambiguous escalation, clearance rejection, retrieval, and barge-in integrity. CI tests and builds every change. On `main`, GitHub OIDC authenticates to AWS, pushes an immutable ECR image, registers the three-container task definition, deploys it, and waits for stability. Follow `docs/deployment.md` for the account-specific AWS, SSM, Qdrant, Langfuse, and LiveKit activation steps.

## Submission map

- Agent orchestration: `app/orchestrator.py`, `app/langgraph_workflow.py`, `app/models.py`
- Three MCP servers: `app/mcp/`
- Four-tier memory/RAG/CAG: `app/memory.py`, `scripts/distill_memory.py`
- S3 ingestion: `scripts/upload_transcripts.py`
- Authored runbooks: `runbooks/` (five files)
- Voice/barge-in: `app/voice.py`
- Langfuse tracing: `app/observability.py`
- ECS/SSM/CI: `Dockerfile`, `infra/`, `.github/workflows/ci.yml`
- Engineering report: `docs/engineering-report.md`
- Deployment runbook: `docs/deployment.md`
- Demo script: `docs/demo-script.md`
- Rubric evidence: `docs/rubric-checklist.md`
