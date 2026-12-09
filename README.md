<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white" />
  <img src="https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white" />
  <img src="https://img.shields.io/badge/LangGraph-0.2+-FF6F00?logo=langchain&logoColor=white" />
  <img src="https://img.shields.io/badge/LiveKit_Agents-1.6+-00C853?logo=livekit&logoColor=white" />
  <img src="https://img.shields.io/badge/Qdrant-1.11-DC244C?logo=qdrant&logoColor=white" />
  <img src="https://img.shields.io/badge/AWS-ECS_Fargate-FF9900?logo=amazonaws&logoColor=white" />
  <img src="https://img.shields.io/badge/License-MIT-yellow" />
</p>

# Zuu Crew Incident Resolution Swarm

> **An enterprise IT support swarm: L1 triage → L2 investigation → L3 resolution, with cited runbooks, four-tier memory, a CAG fast path, a LiveKit voice channel, and human-approved remediation.**

Zuu Crew AI's L1/L2 engineers spend 45+ minutes on critical incidents digging through tickets, dashboards, and old chat threads. This swarm targets an **Average Handling Time under 5 minutes**: it classifies the incident, gathers metrics and logs through isolated MCP tools, recalls how similar incidents were fixed, cites the right runbook, and proposes a remediation that an engineer approves with one click.

The service runs **with zero external credentials**. SQLite, JSONL memory, lexical retrieval, local traces, and mock operations give a deterministic demo and test mode. Adding S3, Qdrant, Langfuse, LiveKit, and OpenAI credentials switches on the production integrations without changing the agent contract.

- Repository: [ashenbgy/finalhackathon](https://github.com/ashenbgy/finalhackathon)
- Built for the Zuu Crew AEE Bootcamp final hackathon.

---

## 📑 Table of Contents

- [Key Features](#-key-features)
- [System Architecture](#️-system-architecture)
- [Agent Pipeline (L1 → L3)](#-agent-pipeline-l1--l3)
- [Memory System (4-Tier)](#-memory-system-4-tier)
- [Retrieval: RAG + CAG](#-retrieval-rag--cag)
- [Data Pipeline](#-data-pipeline)
- [Voice Pipeline](#️-voice-pipeline)
- [MCP Servers (Tool Layer)](#-mcp-servers-tool-layer)
- [Safety and Human Approval](#️-safety-and-human-approval)
- [Tech Stack](#️-tech-stack)
- [Project Structure](#-project-structure)
- [Getting Started](#-getting-started)
- [AWS Deployment](#️-aws-deployment)
- [CI/CD Pipeline](#-cicd-pipeline)
- [Configuration](#️-configuration)
- [API Reference](#-api-reference)
- [Observability and Cost](#-observability-and-cost)
- [Testing](#-testing)
- [Documentation](#-documentation)
- [License](#-license)

---

## ✨ Key Features

| Feature | Description |
|---|---|
| **Multi-Agent Swarm** | LangGraph `StateGraph` running L1 Triage → L2 Investigator → L3 Resolution, passing one typed `IncidentGraphState`. A built-in sequential runner executes the same topology when LangGraph is not installed. |
| **Four Ticket Classes** | Access & Identity, Asset Provisioning, Service Degradation, and Critical Outage, each with its own severity and resolution path. |
| **Cost-Aware Triage** | Keyword rules first, then conversation history, then `gpt-4o-mini` only for ambiguous messages, then a human. Most tickets use no model tokens. |
| **4-Tier Memory** | Short-term session turns, long-term per-class aggregates, episodic incident outcomes, and procedural knowledge distilled from 1,110 historical transcripts. |
| **RAG + CAG** | Source-cited retrieval over five authored runbooks, plus a cache fast path that answers common Tier-1 questions without running the agent chain. |
| **Three Isolated MCP Servers** | Ticketing, Observability, and Action run as separate processes, so read-only diagnostics can never gain mutation rights. |
| **Real-Time Voice** | LiveKit worker with barge-in support; interrupted replies are tagged `[interrupted]` and unsaid text is never stored. |
| **Human-Approved Remediation** | Restarts are allowlisted, need clearance 4, and run only after an engineer approves them in the console or API. |
| **Bounded Tool Use** | Every tool call is capped at three attempts; failures, weak retrieval, and ambiguous input escalate to a human instead of looping. |
| **Observability** | Every CAG lookup, agent hop, tool call, retry, and approval is traced locally and exported to Langfuse, including model cost. |
| **Production Deployment** | One ECS Fargate task with three containers, secrets from SSM Parameter Store, and GitHub Actions CI/CD authenticated with OIDC. |

---

## 🏗️ System Architecture

### High-Level Overview

```
┌──────────────────────────────────────────────────────────────────────┐
│                              CLIENTS                                 │
│   Web console (chat + approve)  │  REST API  │  LiveKit voice rooms  │
└───────────────┬─────────────────┴─────┬──────┴──────────┬────────────┘
                │                       │                 │
                ▼                       ▼                 ▼
┌──────────────────────────────────────────────────────────────────────┐
│                           SERVICE LAYER                              │
│   ┌───────────────────────────┐      ┌───────────────────────────┐   │
│   │ FastAPI app               │      │ LiveKit voice worker      │   │
│   │ (console, incidents,      │      │ (OpenAI STT → swarm →     │   │
│   │  approvals, sessions)     │      │  OpenAI TTS, barge-in)    │   │
│   └─────────────┬─────────────┘      └─────────────┬─────────────┘   │
└─────────────────┼──────────────────────────────────┼─────────────────┘
                  └────────────────┬─────────────────┘
                                   ▼
┌──────────────────────────────────────────────────────────────────────┐
│                  ORCHESTRATION LAYER (LangGraph)                     │
│                                                                      │
│   ┌────────────┐  miss  ┌────────────┐   ┌────────────┐   ┌────────┐ │
│   │ CAG lookup │───────▶│ L1 Triage  │──▶│ L2 Investi-│──▶│ L3     │ │
│   │ (fast path)│        │ (classify, │   │ gator      │   │ Resol- │ │
│   └─────┬──────┘        │  severity) │   │ (evidence) │   │ ution  │ │
│         │ hit           └────────────┘   └────────────┘   └───┬────┘ │
│         ▼                                                     │      │
│   Tier-1 answer                         human approval ◀──────┘      │
└──────────────────────────────────────────────────────────────────────┘
                                   │
                                   ▼
┌──────────────────────────────────────────────────────────────────────┐
│                      TOOL LAYER (MCP servers)                        │
│   ┌──────────────────┐   ┌──────────────────┐   ┌──────────────────┐ │
│   │ Ticketing        │   │ Observability    │   │ Action           │ │
│   │ (read-only SQL)  │   │ (health, metrics,│   │ (allowlist +     │ │
│   │                  │   │  logs)           │   │  approval gate)  │ │
│   └──────────────────┘   └──────────────────┘   └──────────────────┘ │
└──────────────────────────────────┬───────────────────────────────────┘
                                   ▼
┌──────────────────────────────────────────────────────────────────────┐
│                        DATA / STORAGE LAYER                          │
│   ┌──────────────┐   ┌──────────────┐   ┌──────────────┐   ┌───────┐ │
│   │ SQLite       │   │ Qdrant       │   │ JSONL memory │   │ S3    │ │
│   │ (6-table ops │   │ (memory +    │   │ (offline     │   │ (1,110│ │
│   │  database)   │   │  shared CAG) │   │  fallback)   │   │ logs) │ │
│   └──────────────┘   └──────────────┘   └──────────────┘   └───────┘ │
└──────────────────────────────────────────────────────────────────────┘
```

### AWS Cloud Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│                         AWS Cloud (ap-south-1)                       │
│                                                                      │
│   ┌──────────────────┐   ┌──────────────────┐   ┌──────────────────┐ │
│   │ Amazon ECR       │   │ SSM Parameter    │   │ Amazon S3        │ │
│   │ (immutable image │   │ Store (secrets)  │   │ (transcripts)    │ │
│   │  per commit SHA) │   │                  │   │                  │ │
│   └────────┬─────────┘   └────────┬─────────┘   └────────┬─────────┘ │
│            │ pull                 │ inject at start      │ read      │
│            ▼                      ▼                      ▼           │
│   Internet ──▶ ALB ──▶ ┌──────────────────────────────────────────┐  │
│                        │ ECS Fargate task (1 vCPU, 2 GB)          │  │
│                        │  ┌───────┐  ┌───────────────┐  ┌───────┐ │  │
│                        │  │ api   │  │ memory-worker │  │ voice │ │  │
│                        │  │ :8000 │  │ (S3 → Qdrant) │  │worker │ │  │
│                        │  └───────┘  └───────────────┘  └───────┘ │  │
│                        └──────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────────────┘
        External services: Qdrant Cloud · Langfuse · LiveKit Cloud · OpenAI
```

> **Status:** the system was deployed and graded on ECS Fargate; that deployment has since been taken down. [`docs/deployment.md`](docs/deployment.md) walks through redeploying it.

---

## 🤖 Agent Pipeline (L1 → L3)

```mermaid
flowchart LR
  U[Chat / Voice] --> C{CAG hit?}
  C -->|yes| F[Tier-1 answer]
  C -->|no| L1[L1 Triage]
  L1 --> L2[L2 Investigator]
  L2 --> TM[Ticketing MCP]
  L2 --> OM[Observability MCP]
  L2 --> L3[L3 Resolution]
  L3 --> R[(Runbooks + procedural memory)]
  L3 --> AM[Action MCP]
  AM --> H{Engineer approves?}
  H -->|yes, clearance 4| X[Mock restart executed]
  L1 & L2 & L3 --> LF[Local traces / Langfuse]
  S3[(S3 transcripts)] --> D[Distillation worker]
  D --> R
  D --> C
```

| Stage | Role | What It Does |
|---|---|---|
| **CAG** | Fast path | Answers high-frequency Tier-1 questions (for example "How do I reset my VPN?") straight from the cache, skipping the agent chain. |
| **L1 Triage** | Classifier | Assigns ticket class, severity, and affected service. Routes in this order: keyword rules on the current message → conversation history → `gpt-4o-mini` → human. The route is recorded in `metadata.triage_method`. |
| **L2 Investigator** | Evidence | Checks employee clearance, assets, service health, metrics, and logs through the MCP tools (three attempts max per tool), then recalls similar incidents from `incident_history`, episodic, and procedural memory. |
| **L3 Resolution** | Runbooks + actions | Retrieves and cites the best-matching runbook, proposes the next step, and for critical outages records a pending restart for human approval. Weak evidence produces a clarifying question and a human escalation instead of a guess. |
| **Human approval** | Change control | An engineer with clearance 4 approves the pending action from the console or `POST /v1/incidents/{session_id}/approve`. |

| Ticket class | Example | Severity | Path |
|---|---|---|---|
| Access & Identity | VPN reset | low | CAG fast path + SQL clearance check |
| Asset Provisioning | Broken laptop | medium | `assets_inventory` lookup → replacement workflow |
| Service Degradation | Slow checkout API | high | Metrics and logs via MCP → runbook from procedural memory |
| Critical Outage | Redis OOM | critical | Report by chat or LiveKit voice → clearance check → approved mock restart via MCP |

---

## 🧠 Memory System (4-Tier)

```
┌──────────────────────────────────────────────────────────────┐
│                     MEMORY ARCHITECTURE                      │
│                                                              │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  Tier 1: SHORT-TERM                                    │  │
│  │  • Per-session conversation turns                      │  │
│  │  • Last 8 turns feed triage and investigation          │  │
│  │  • Only delivered speech is stored (barge-in safe)     │  │
│  └────────────────────────────────────────────────────────┘  │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  Tier 2: LONG-TERM                                     │  │
│  │  • Aggregates per ticket class from distillation       │  │
│  │  • One upserted record per class, kept across restarts │  │
│  └────────────────────────────────────────────────────────┘  │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  Tier 3: EPISODIC                                      │  │
│  │  • Every handled incident: problem, class, outcome     │  │
│  │  • "How did we fix this last time?" recall             │  │
│  │  • Holds pending actions and who approved them         │  │
│  └────────────────────────────────────────────────────────┘  │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  Tier 4: PROCEDURAL                                    │  │
│  │  • Problem / root cause / resolution distilled from    │  │
│  │    1,110 S3 transcripts, each with its S3 source URI   │  │
│  │  • Searched by L2 alongside incident_history           │  │
│  └────────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────┘
```

With `QDRANT_URL` set, tiers 2–4 and the CAG live in Qdrant collections shared by every container, with a recoverable local JSONL copy. Without it, the same interface runs on local JSONL files.

---

## 🔍 Retrieval: RAG + CAG

| Strategy | How It Works | Used For |
|---|---|---|
| **RAG** | Scores the five authored runbooks and memory records against the incident, keeps matches above a threshold, and cites the exact source path. Below the threshold, the agent asks for clarification instead of answering. | Runbook retrieval, similar-incident recall |
| **CAG** | Looks the question up in a cache of reviewed Tier-1 answers and returns on a match scoring 0.55 or higher. In production the cache is a shared Qdrant collection. | Repeated FAQ-style questions, answered instantly |

Vectors are deterministic 256-dimension hashed bag-of-words embeddings: no model download, no embedding API cost, and identical results offline and in Qdrant.

---

## 🔄 Data Pipeline

```
 1,110 JSON transcripts ──▶ upload_transcripts.py ──▶ S3 ──▶ distill_memory.py ──▶ Qdrant
   (chat + voice logs)       (SHA-256 idempotent)          (gpt-4o-mini,          (procedural,
                                                            typed output)          long-term, CAG)
```

1. **S3 upload:** a boto3 script uploads the raw transcripts. SHA-256 metadata makes re-runs idempotent.
2. **Distillation:** the worker pages S3 directly (nothing is read from local disk) and uses `gpt-4o-mini` with a typed schema to extract problem, root cause, and resolution. It retries at most three times, and falls back to rule-based extraction without a key. Checkpoints skip S3 object versions that were already processed.
3. **CAG population:** reviewed high-frequency Tier-1 questions are published to the shared CAG collection.

---

## 🎙️ Voice Pipeline

```
    User speaks                         User hears
         │                                   ▲
         ▼                                   │
  ┌──────────────┐                   ┌──────────────┐
  │ OpenAI STT   │                   │ OpenAI TTS   │
  │ gpt-4o-mini- │                   │ tts-1        │
  │ transcribe   │                   │ (alloy)      │
  └──────┬───────┘                   └──────▲───────┘
         │ final transcript                 │ reply text
         ▼                                  │
  ┌──────────────────────────────────────────┴───┐
  │ Overridden llm_node → incident swarm         │
  │ (CAG or L1 → L2 → L3, voice_pipeline timing) │
  └──────────────────────────────────────────────┘
```

- **Swarm as the brain:** the LiveKit `llm_node` is overridden to return the swarm's response. A `gpt-4o-mini` LLM is configured only because LiveKit requires one before it calls the node; it is never invoked.
- **Barge-in integrity:** interruptions are allowed. Memory stores LiveKit's actual playout transcript, tags interrupted replies `[interrupted]`, and never saves text the user did not hear.
- **Latency evidence:** each turn records `voice_pipeline` latency in the trace and in `metadata.voice_pipeline_latency_ms`.
- **Interim-safe:** only final transcripts trigger the swarm, so interim STT hypotheses cannot cancel a reply.

---

## 🔧 MCP Servers (Tool Layer)

| MCP Server | Tools | Permissions |
|---|---|---|
| **Ticketing** | `get_employee_clearance`, `search_incident_history`, `lookup_asset`, `list_employee_assets` | Read-only, parameterized SQL |
| **Observability** | `query_service_health`, `query_metrics`, `query_logs` | Read-only |
| **Action** | `execute_remediation` | Mutations; allowlist + clearance + explicit approval |

Run any server with `python -m app.mcp.ticketing_server` (or `observability_server` / `action_server`) and verify every registered tool with `python -m scripts.smoke_mcp`.

---

## 🛡️ Safety and Human Approval

- **Allowlist:** only `restart_service`, `warm_cache`, `reset_vpn_session`, and `replace_asset` can run.
- **Clearance:** restarts need clearance 4 and other actions need clearance 2. The approver's clearance is read from the employee table, never from the request.
- **Explicit approval:** L3 only proposes. It records the pending action in episodic memory, and an engineer approves it with the console's **APPROVE** button or `POST /v1/incidents/{session_id}/approve`. Each pending action runs at most once, and the approval is traced as `human_approval`.
- **Kill switch:** `ALLOW_REMEDIATION=false` blocks all execution, even approved actions.
- **No auto-remediation:** nothing runs without a human, by design.

> The API has no authentication. Put SSO or JWT in front of it before exposing it publicly.

---

## 🛠️ Tech Stack

### Backend
| Component | Technology |
|---|---|
| Framework | **FastAPI** + **Uvicorn** |
| Agent Orchestration | **LangGraph** `StateGraph` |
| LLMs | **OpenAI gpt-4o-mini** (ambiguous triage, distillation) |
| Vector Store | **Qdrant** (memory tiers + shared CAG) |
| Operations Database | **SQLite** seeded from the provided 6-table SQL |
| Tool Protocol | **MCP** (Model Context Protocol), three servers |
| Voice | **LiveKit Agents** + OpenAI STT/TTS |
| Observability | **Langfuse** (traces, OpenAI cost tracking) |
| Validation | **Pydantic v2** |

### Frontend
| Component | Technology |
|---|---|
| Console | Single-file HTML/CSS/JS served by FastAPI, with no build step |

### Infrastructure
| Component | Technology |
|---|---|
| Containers | **Docker** (`python:3.12-slim`, non-root user, healthcheck) |
| Compute | **AWS ECS Fargate** (API, memory worker, voice worker in one task) |
| Image Registry | **Amazon ECR** (immutable tag per commit) |
| Secrets | **AWS SSM Parameter Store** |
| Storage | **Amazon S3** (transcripts) |
| CI/CD | **GitHub Actions** with OIDC (no stored AWS keys) |
| Local Stack | **Docker Compose** (API + Qdrant) |

---

## 📁 Project Structure

```
finalhackathon/
├── app/
│   ├── api.py                  # FastAPI: console, incidents, approvals, sessions
│   ├── orchestrator.py         # L1/L2/L3 agents, triage routing, approval flow
│   ├── langgraph_workflow.py   # LangGraph StateGraph topology
│   ├── models.py               # IncidentState / IncidentGraphState
│   ├── memory.py               # 4-tier memory, RAG, CAG (JSONL + Qdrant)
│   ├── tools.py                # Ticketing, observability, action tools
│   ├── mcp/                    # Three MCP servers
│   ├── voice.py                # LiveKit voice worker
│   ├── worker.py               # S3 → Qdrant memory worker
│   ├── observability.py        # Local traces + Langfuse export
│   ├── database.py             # SQLite operations database
│   ├── factory.py              # Dependency wiring
│   ├── config.py               # Environment settings
│   └── static/index.html       # Incident command console
├── scripts/
│   ├── upload_transcripts.py   # boto3 S3 upload (idempotent)
│   ├── distill_memory.py       # LLM distillation into memory
│   ├── init_db.py              # Seed the operations database
│   └── smoke_mcp.py            # Verify MCP tool registration
├── runbooks/                   # Five authored runbooks
├── data/                       # Seed SQL + historical transcripts
├── infra/                      # ECS task definition, IAM, OIDC, SSM templates
├── docs/                       # Engineering report, deployment, demo script, rubric
├── tests/                      # Swarm, memory, and API tests
├── .github/workflows/ci.yml    # Test, build, deploy
├── Dockerfile
├── docker-compose.yml
└── Makefile
```

---

## 🚀 Getting Started

### Prerequisites

- Python 3.11+
- Docker (optional, for Compose)
- Optional credentials: OpenAI, Qdrant, Langfuse, LiveKit, AWS. Everything runs offline without them.

### 1. Install

```bash
cp .env.example .env
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
python -m scripts.init_db
```

### 2. Run Locally

```bash
uvicorn app.api:app --reload
```

Open the console at `http://localhost:8000` or the API docs at `http://localhost:8000/docs`. Shortcuts: `make init`, `make run`, `make test`, `make compose`.

Report an incident:

```bash
curl -s http://localhost:8000/v1/incidents \
  -H 'content-type: application/json' \
  -d '{"message":"Redis is out of memory on prod-cache-01","employee_id":"EMP-0010"}'
```

Approve the proposed restart for that session (requires `ALLOW_REMEDIATION=true`):

```bash
curl -s http://localhost:8000/v1/incidents/SESSION_ID/approve \
  -H 'content-type: application/json' \
  -d '{"employee_id":"EMP-0010"}'
```

### 3. Run with Docker Compose

```bash
docker compose up --build
```

This starts the API with a local Qdrant on `http://localhost:8000`.

### 4. Voice

```bash
python -m app.voice console   # talk to the swarm with your microphone
python -m app.voice dev       # join LiveKit rooms (needs LIVEKIT_* credentials)
```

### 5. Data Pipeline

```bash
python -m scripts.upload_transcripts --bucket YOUR_BUCKET --region ap-south-1
python -m scripts.distill_memory --bucket YOUR_BUCKET --region ap-south-1
```

---

## ☁️ AWS Deployment

One ECS Fargate task runs three containers from the same image:

| Container | Command | Purpose |
|---|---|---|
| `api` | `uvicorn app.api:app` | Console and REST API behind the ALB |
| `memory-worker` | `python -m app.worker` | Idempotent S3 → Qdrant distillation |
| `voice-worker` | `python -m app.voice start` | LiveKit room worker |

Secrets (OpenAI, Qdrant, Langfuse, LiveKit) are resolved from SSM Parameter Store at task start; nothing secret is baked into the image. IAM policies, the OIDC trust policy, and SSM templates are in [`infra/`](infra/). See [`docs/deployment.md`](docs/deployment.md) for the step-by-step setup.

---

## 🔄 CI/CD Pipeline

```
 push / PR ──▶ ruff lint ──▶ pytest ──▶ docker build
                                             │ (main only)
                                             ▼
             GitHub OIDC ──▶ AWS role ──▶ push image to ECR (tag = commit SHA)
                                             │
                                             ▼
             render task definition ──▶ deploy to ECS ──▶ wait for stability
```

No long-lived AWS keys are stored in GitHub: the deploy job assumes an IAM role through OIDC, restricted to this repository.

---

## ⚙️ Configuration

All settings come from environment variables (see [`.env.example`](.env.example)).

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_PATH` / `SOURCE_SQL_PATH` | `./zuucrew.db` / `./data/zuucrew_ops.sql` | Operations database and its seed |
| `MEMORY_PATH` | `./memory_store` | Local memory, sessions, and traces |
| `QDRANT_URL` / `QDRANT_API_KEY` | empty | Switches memory and CAG to Qdrant |
| `S3_BUCKET` / `S3_PREFIX` / `AWS_REGION` | — / `historical-transcripts/` / `ap-south-1` | Transcript source |
| `OPENAI_API_KEY` | empty | Enables model triage, LLM distillation, voice |
| `TRIAGE_MODEL` / `DISTILLATION_MODEL` | `gpt-4o-mini` | Small models for routing and extraction |
| `VOICE_STT_MODEL` / `VOICE_TTS_MODEL` / `VOICE_TTS_VOICE` | `gpt-4o-mini-transcribe` / `tts-1` / `alloy` | Voice models |
| `LIVEKIT_URL` / `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` | empty | LiveKit connection |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST` | empty / cloud | Trace and cost export |
| `MAX_TOOL_RETRIES` | `3` | Tool attempt budget per incident |
| `ALLOW_REMEDIATION` | `false` | Kill switch for approved actions |

---

## 📡 API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/` | `GET` | Incident command console |
| `/health` | `GET` | Health check |
| `/v1/incidents` | `POST` | Report an incident: `{message, employee_id?, session_id?}` → full incident state |
| `/v1/incidents/{session_id}/approve` | `POST` | Approve the pending remediation: `{employee_id}`. Returns 403 on low clearance, 404 when nothing is pending, 409 when already executed |
| `/v1/sessions/{session_id}` | `GET` | Conversation history for a session |
| `/docs` | `GET` | Interactive OpenAPI docs |

---

## 📊 Observability and Cost

- **Tracing:** every CAG lookup, agent hop, routing decision, tool result, retry, and approval is written to `memory_store/traces/<session>.json` and exported to Langfuse when keys are set. The chain reads `CAG → L1_triage → L2_investigator → L3_resolution`.
- **Cost tracking:** model calls go through the Langfuse OpenAI wrapper, so token usage and cost appear in the Langfuse cost view.
- **Model routing:** CAG hits and keyword triage cost no tokens. `gpt-4o-mini` runs only for ambiguous triage and for distillation, never for every request.
- **Voice latency:** each voice turn records a `voice_pipeline` span with its timing.

---

## 🧪 Testing

```bash
pytest -q
ruff check app scripts tests
```

The suite covers full L1 → L2 → L3 routing, Redis OOM runbook citation, CAG short-circuiting, graceful ambiguous escalation, three-retry tool fallback and its trace, episodic recall, barge-in tagging, triage routing (history and small-model fallback, whole-word matching), and the approval flow (clearance, single execution, API status codes).

---

## 📚 Documentation

| Document | Contents |
|---|---|
| [`docs/engineering-report.md`](docs/engineering-report.md) | Design decisions and trade-offs |
| [`docs/deployment.md`](docs/deployment.md) | AWS, SSM, Qdrant, Langfuse, and LiveKit setup |
| [`docs/demo-script.md`](docs/demo-script.md) | Walkthrough of the demo |
| [`docs/rubric-checklist.md`](docs/rubric-checklist.md) | Where each grading item is implemented |

---

## 📄 License

The source code is released under the [MIT License](LICENSE).

The MIT License does not cover `data/`: the seed database and historical transcripts belong to Zuu Crew AI (Pvt) Ltd and are included only for the hackathon.
