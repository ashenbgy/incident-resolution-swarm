# Production Deployment Runbook

This runbook covers only the required production deployment. The operator needs an AWS account, a Qdrant deployment, a Langfuse project, a LiveKit project, and an OpenAI API key.

## 1. Create the private S3 corpus

Create a private bucket in the selected AWS region with public access blocked, default encryption, and versioning. Set `S3_BUCKET` and `AWS_REGION`, then upload the supplied corpus:

```bash
python -m scripts.upload_transcripts --bucket "$S3_BUCKET" --region "$AWS_REGION"
```

Verify that all 1,111 supplied JSON files exist. The brief says 1,050 transcripts, while the delivered package contains 1,110 transcripts plus `_manifest.json`; the implementation uploads the complete package and excludes the manifest from distillation.

## 2. Configure Qdrant, Langfuse, and LiveKit

Create the three projects and place their URL/key values in `.env` for local validation. Run the one-time distillation:

```bash
python -m scripts.distill_memory --bucket YOUR_BUCKET --region ap-south-1
```

Confirm Qdrant collections `zuucrew_long_term`, `zuucrew_episodic`, and `zuucrew_procedural`. Submit “How to reset VPN?” and verify `cache_hit=true`. Submit a Redis OOM report and confirm the cited runbook and procedural memory.

Also confirm `zuucrew_cag` and `zuucrew_ingestion` exist. The ingestion collection stores each S3 URI and ETag only after its batch completes, so recurring workers skip unchanged objects before downloading or invoking the model. Run the distiller a second time and confirm it prints `distilled=0`.

Start `python -m app.voice dev`, join the LiveKit room, report “database is down,” interrupt the response, and confirm the stored assistant turn starts with `[interrupted]`. Check the `voice_pipeline` span for latency metadata.

## 3. Create AWS deployment resources

Create an ECR repository, ECS cluster, Fargate service, internet-facing ALB and target group on port 8000, CloudWatch log group `/ecs/zuucrew-incident-swarm`, ECS execution role, and task role. Attach `infra/iam-task-role-policy.json` to the task role for S3 access. Attach AWS's managed `AmazonECSTaskExecutionRolePolicy` plus `infra/iam-execution-role-policy.json` to the execution role so ECS can pull images, write logs, and resolve SSM secrets, after replacing the bucket, account, region, and KMS placeholders.

Run each command in `infra/ssm-parameters.example` with the real values. Secret values use `SecureString`. Never place those values in GitHub variables or the task definition.

The Fargate task runs three required containers from one immutable image:

1. `api` — FastAPI and browser console.
2. `memory-worker` — hourly S3-to-Qdrant distillation.
3. `voice-worker` — LiveKit room worker with OpenAI STT/TTS.

## 4. Configure GitHub Actions

Create a GitHub production environment with secret `AWS_DEPLOY_ROLE_ARN` and variables `AWS_REGION`, `ECR_REPOSITORY`, `ECS_CLUSTER`, `ECS_SERVICE`, `TASK_EXECUTION_ROLE_ARN`, and `TASK_ROLE_ARN`. Replace `AWS_ACCOUNT_ID` in `infra/github-oidc-trust-policy.json` and `infra/github-deploy-role-policy.json` before creating the role. Deploys are manual: open the Actions tab, choose **CI and ECS deploy**, and click **Run workflow** on `main`. The deploy job assumes the role using GitHub OIDC, pushes a SHA-tagged image, resolves task placeholders, registers the task definition, deploys it, and waits for service stability.

## 5. Acceptance checks

- Open the ALB URL and `/health`; both must return HTTP 200.
- Confirm all three ECS containers are healthy/running and emitting CloudWatch logs.
- Run the four incident types and the ambiguous-input fallback.
- Confirm a CAG response bypasses L1/L2/L3.
- Confirm Langfuse shows `cag_lookup`, L1, L2, L3, tool observations, routing decision, latency, and model cost where applicable.
- Complete a LiveKit voice incident, then interrupt another response and inspect memory.
- Confirm no secret occurs in source, image history, task environment plaintext, or GitHub logs.
