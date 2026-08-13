#!/usr/bin/env python3
"""Upload every historical transcript to S3 with checksum metadata."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path


def upload(source: Path, bucket: str, prefix: str, region: str) -> tuple[int, int]:
    """Upload JSON files idempotently; return uploaded and skipped counts."""
    import boto3
    from botocore.exceptions import ClientError

    if not bucket.strip():
        raise ValueError("S3 bucket is required")
    if not source.is_dir():
        raise FileNotFoundError(f"Transcript directory not found: {source}")

    client = boto3.client("s3", region_name=region)
    uploaded = skipped = 0
    for path in sorted(source.glob("*.json")):
        body = path.read_bytes()
        digest = hashlib.sha256(body).hexdigest()
        key = f"{prefix.rstrip('/')}/{path.name}"
        try:
            remote = client.head_object(Bucket=bucket, Key=key)
            if remote.get("Metadata", {}).get("sha256") == digest:
                skipped += 1
                continue
        except ClientError as exc:
            if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 404:
                raise
        client.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/json",
                          Metadata={"sha256": digest})
        uploaded += 1
    return uploaded, skipped


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("data/historical_transcripts"))
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--prefix", default="historical-transcripts/")
    parser.add_argument("--region", default="ap-south-1")
    args = parser.parse_args()
    complete, unchanged = upload(args.source, args.bucket, args.prefix, args.region)
    print(f"uploaded={complete} skipped={unchanged}")
