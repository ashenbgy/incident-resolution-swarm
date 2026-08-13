# Engineering Report: Enterprise IT Support and Incident Resolution Swarm

## Problem and design

Zuu Crew’s support challenge is not simply a chatbot problem. The supplied records describe four operational paths with different risk: access and identity requests are frequent and often safe to answer immediately; asset provisioning requires inventory and workflow checks; service degradation requires evidence from metrics and logs; critical outages require controlled escalation and potentially dangerous actions. A single unconstrained agent would blur these boundaries and make its decisions difficult to audit. The implementation therefore uses a structured `IncidentState` and three explicit specialists: L1 classifies and establishes severity, L2 gathers evidence, and L3 retrieves known procedures and proposes a resolution. The state records agent path, evidence, memories, runbooks, actions, retries, status, and latency, making every decision inspectable.

The graph has a pre-routing Cache-Augmented Generation check. High-frequency access questions such as VPN reset, MFA failure, and account lockout return reviewed answers without invoking the full workflow. This lowers latency and cost while keeping a conservative similarity threshold to avoid unsafe cache matches. All other requests traverse L1, L2, and L3. Classification is deterministic, which makes routing fast and testable. Ambiguous inputs explicitly set the human-escalation flag and weak retrieval matches are discarded instead of citing an unrelated procedure.

## Tools, safety, and observability

Tooling is divided into ticketing, observability, and action MCP domains. Ticketing queries employees, assets, services, live tickets, and historical incidents through parameterized SQL. Observability returns service health, server saturation, and mock log signatures. The action domain owns all mutations and accepts only four allowlisted actions. A service restart requires clearance level four and explicit human approval. Automatic remediation is deliberately disabled; this assignment implements only the required controlled action path.

Each specialist hop and CAG lookup is a trace span. Local JSON traces guarantee evidence during an offline demonstration; configured Langfuse credentials export the same chain to a hosted project. Tool evidence includes attempt numbers, and calls are capped at three retries before human escalation. Observability failure never blocks incident handling: Langfuse export errors are logged, while the operational response continues. No credentials are present in source or images. Local settings come from environment variables, and the ECS task definition resolves production values from SSM Parameter Store.

## Memory and knowledge pipeline

The memory design implements four distinct roles. Short-term memory keeps delivered conversation turns per session. Long-term memory provides durable organizational facts. Episodic memory records completed swarm runs and their outcomes. Procedural memory stores distilled problem, root-cause, and resolution records from historical transcripts. Runbooks are a curated procedural source rather than generated text: five Markdown documents cover Redis OOM, authentication 502s, general degradation, access/identity, and asset replacement. Retrieval returns exact source paths so the L3 answer can cite its basis.

The data pipeline honors the requirement that production distillation read from S3 instead of the local transcript directory. An idempotent boto3 uploader attaches a SHA-256 checksum to every object and skips unchanged content. The distillation worker paginates S3, extracts evidence-backed fields, preserves a source URI, appends procedural records, and populates the Tier-1 CAG. A JSONL lexical store is supplied as a deterministic development fallback; the memory boundary permits Qdrant to replace it in deployment. This approach allows a reviewer to run the project without cloud accounts while retaining the prescribed production flow.

## Voice and latency

The LiveKit `AgentServer` uses OpenAI `gpt-4o-mini-transcribe` for speech-to-text and `gpt-4o-mini-tts` for speech output. Its custom LLM node calls the bounded incident graph instead of launching a second agent loop. End-to-end processing latency is captured in a `voice_pipeline` span with a two-second target. LiveKit’s final playout transcript is saved after each assistant turn; when the user barges in, only the delivered fragment is stored with an `[interrupted]` tag. Unspoken completion text never enters memory, preventing later turns from relying on information the user did not hear.

## Production delivery, testing, and trade-offs

The service is packaged as a non-root Python 3.12 container with a health check. Docker Compose supplies a local API and Qdrant environment. GitHub Actions installs dependencies, lints, tests, builds the container, authenticates to AWS through short-lived OIDC credentials, pushes an immutable SHA-tagged image to ECR, registers the new task definition, and waits for ECS stability. One Fargate task runs the API, S3 memory worker, and LiveKit voice worker. The task definition includes CloudWatch logging, health checks, resource limits, least-privilege IAM guidance, and SSM secret references.

Unit tests validate specialist ordering, correct Redis runbook citation, CAG short-circuit behavior, graceful handling of ambiguous reports, clearance enforcement, memory retrieval, and interruption integrity. The core test suite uses only the standard library and an isolated SQLite database, making it reliable in restricted environments.

The main deliberate trade-off is that external platforms cannot be made live without owner credentials and AWS resources. The repository supplies complete integration boundaries and deployable configuration, but an operator must create the bucket, Qdrant/Langfuse/LiveKit projects, ECR repository, ECS service, ALB, IAM roles, and SSM parameters. This separation is appropriate: infrastructure creation and external account access are privileged operational actions, not safe assumptions for application code.
