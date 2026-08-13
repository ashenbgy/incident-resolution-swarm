#!/usr/bin/env python3
"""Distill S3 transcripts into procedural records and a Tier-1 CAG cache."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app.memory import MemoryStore, QdrantMemoryStore


class ExtractedProcedure(BaseModel):
    """Strict LLM output stored as procedural memory."""

    problem: str = Field(min_length=3)
    root_cause: str = Field(min_length=3)
    resolution: str = Field(min_length=3)


def objects_from_s3(bucket: str, prefix: str, region: str) -> Iterable[dict[str, Any]]:
    """Yield transcripts directly from S3; production ingestion never reads local files."""
    import boto3

    client = boto3.client("s3", region_name=region)
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            if item["Key"].endswith(".json"):
                body = client.get_object(Bucket=bucket, Key=item["Key"])["Body"].read()
                transcript = json.loads(body)
                transcript["_source_uri"] = f"s3://{bucket}/{item['Key']}"
                yield transcript


def distill(transcript: dict[str, Any]) -> dict[str, Any]:
    """Extract evidence-backed problem, root-cause hint, and resolution from one transcript."""
    user = [item["text"] for item in transcript.get("messages", []) if item.get("role") == "user"]
    agent = [item["text"] for item in transcript.get("messages", []) if item.get("role") == "agent"]
    resolution = agent[-2] if len(agent) > 1 else (agent[-1] if agent else "")
    cause_match = re.search(r"(?:root cause|because of|caused by|traced .*? to)[: ]+(.{10,180})", resolution, re.IGNORECASE)
    return {
        "transcript_id": transcript.get("transcript_id"),
        "ticket_type": transcript.get("ticket_type"),
        "problem": user[0] if user else "unknown",
        "root_cause": cause_match.group(1) if cause_match else "not explicitly stated",
        "resolution": resolution,
        "satisfaction_score": transcript.get("satisfaction_score"),
        "source": transcript.get(
            "_source_uri", f"s3://transcripts/{transcript.get('transcript_id')}.json"
        ),
    }


def distill_with_llm(transcript: dict[str, Any]) -> dict[str, Any]:
    """Use a low-cost model for structured extraction when credentials are supplied."""
    if not os.getenv("OPENAI_API_KEY"):
        return distill(transcript)
    if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
        from langfuse.openai import OpenAI
    else:
        from openai import OpenAI

    completion = None
    for attempt in range(3):
        try:
            completion = OpenAI().responses.parse(
                model=os.getenv("DISTILLATION_MODEL", "gpt-4o-mini"),
                instructions=(
                    "Extract an IT support procedure using only facts explicitly present in the "
                    "transcript. Never invent commands, causes, or outcomes. Use 'not explicitly "
                    "stated' when the root cause is absent."
                ),
                input=json.dumps(transcript),
                text_format=ExtractedProcedure,
            )
            break
        except Exception:  # noqa: BLE001 - SDK/network errors are retried then safely degraded
            if attempt == 2:
                return distill(transcript)
            time.sleep(2**attempt)
    assert completion is not None and completion.output_parsed is not None
    extracted = completion.output_parsed.model_dump()
    return {
        "transcript_id": transcript.get("transcript_id"),
        "ticket_type": transcript.get("ticket_type"),
        **extracted,
        "satisfaction_score": transcript.get("satisfaction_score"),
        "source": transcript.get(
            "_source_uri", f"s3://transcripts/{transcript.get('transcript_id')}.json"
        ),
    }


def build_memory(records: Iterable[dict[str, Any]], store: MemoryStore) -> int:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    problem_signatures: Counter[str] = Counter()
    count = 0
    for transcript in records:
        record = distill_with_llm(transcript)
        store.put("procedural", record)
        grouped[record["ticket_type"]].append(record)
        problem = record["problem"].lower()
        for signature, terms in {
            "vpn_reset": ("vpn", "connect"),
            "mfa_failure": ("mfa", "token", "totp", "code"),
            "account_lockout": ("locked", "lockout", "password"),
            "sso_failure": ("sso", "single sign"),
        }.items():
            if any(term in problem for term in terms):
                problem_signatures[signature] += 1
        count += 1
    reviewed_answers = {
        "vpn_reset": ("how to reset vpn", "Verify your identity, disconnect the stale VPN session, then reconnect and complete MFA. If that fails, open an access ticket."),
        "mfa_failure": ("my mfa token is not working", "Check device time sync, retry one fresh code, then request TOTP re-enrollment after identity verification."),
        "account_lockout": ("i am locked out of my account", "Wait for the lockout window, verify identity, then use the password reset flow. Support can clear a stale lock after verification."),
        "sso_failure": ("sso is not working", "Check identity-provider health and your approved group membership. Do not bypass conditional-access controls."),
    }
    cache = {
        reviewed_answers[key][0]: reviewed_answers[key][1]
        for key, _ in problem_signatures.most_common()
        if problem_signatures[key] >= 2
    }
    store.save_cag(cache)
    for ticket_type, items in grouped.items():
        store.put("long_term", {
            "topic": f"historical support profile: {ticket_type}",
            "ticket_type": ticket_type,
            "transcript_count": len(items),
            "average_satisfaction": round(
                sum(float(item.get("satisfaction_score") or 0) for item in items) / len(items), 2
            ),
            "source": "aggregated S3 transcript corpus",
        })
    (store.root / "cag_population.json").write_text(
        json.dumps({"frequencies": problem_signatures, "cached_questions": list(cache)}, indent=2),
        encoding="utf-8",
    )
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--prefix", default="historical-transcripts/")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--memory-path", type=Path, default=Path("memory_store"))
    parser.add_argument("--qdrant-url", default=os.getenv("QDRANT_URL", ""))
    args = parser.parse_args()
    store = (QdrantMemoryStore(args.memory_path, args.qdrant_url, os.getenv("QDRANT_API_KEY", ""))
             if args.qdrant_url else MemoryStore(args.memory_path))
    total = build_memory(objects_from_s3(args.bucket, args.prefix, args.region), store)
    print(f"distilled={total}")
