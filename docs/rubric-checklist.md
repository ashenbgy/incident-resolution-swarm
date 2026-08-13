# Required Rubric Evidence

## Part 1 — Agent Orchestration (30)

- Typed LangGraph `IncidentGraphState`: `app/models.py`, `app/langgraph_workflow.py`.
- Stateful L1 triage → L2 investigator → L3 resolution: `app/orchestrator.py`.
- Langfuse agent, tool, routing, retry, and latency observations: `app/observability.py`.
- Maximum three tool attempts and human fallback: `MAX_TOOL_RETRIES=3`.

## Part 2 — RAG and Memory (25)

- Five authored, source-cited runbooks: `runbooks/`.
- Short-term delivered session turns, long-term corpus aggregates, episodic handled incidents, and procedural transcript memories: `app/memory.py`, `scripts/distill_memory.py`.
- Mandatory idempotent boto3 upload and S3-only runtime distillation: `scripts/upload_transcripts.py`, `app/worker.py`.
- Qdrant collections and typed GPT-4o-mini extraction with source URIs.
- Frequency-selected CAG cache and full-graph bypass.
- Retrieval confidence threshold rejects unrelated chunks.

## Part 3 — Voice Path (25)

- LiveKit `AgentServer` and `AgentSession`: `app/voice.py`.
- OpenAI STT/TTS, bounded deterministic response path, and interruptible speech.
- Actual playout transcript storage with `[interrupted]`; unspoken content excluded.
- `voice_pipeline` timing metadata with a 2,000 ms target.

## Part 4 — Production Deployment (20)

- Non-root health-checked container: `Dockerfile`.
- ECS Fargate task with API, memory worker, and voice worker: `infra/ecs-task-definition.json`.
- SSM `SecureString` references and least-privilege policy template: `infra/`.
- GitHub OIDC CI/CD, immutable ECR image, task registration, deploy, and stability wait: `.github/workflows/ci.yml`.
- Deterministic no-token routing/CAG and GPT-4o-mini distillation cost visible through Langfuse.

Bonus features are intentionally outside scope.
