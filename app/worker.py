"""Long-running S3-to-procedural-memory ingestion worker for ECS."""

from __future__ import annotations

import logging
import os
import time

from dotenv import load_dotenv

load_dotenv()

from app.config import settings
from app.memory import MemoryStore, QdrantMemoryStore
from scripts.distill_memory import build_memory, objects_from_s3

logger = logging.getLogger("zuucrew.memory-worker")


def run_once() -> int:
    """Ingest the configured S3 corpus once and return the record count."""
    if not settings.s3_bucket:
        raise RuntimeError("S3_BUCKET is required for the memory worker")
    store = (
        QdrantMemoryStore(
            settings.memory_path,
            settings.qdrant_url,
            os.getenv("QDRANT_API_KEY", ""),
        )
        if settings.qdrant_url
        else MemoryStore(settings.memory_path)
    )
    return build_memory(
        objects_from_s3(
            settings.s3_bucket, settings.s3_prefix, settings.aws_region, store
        ),
        store,
    )


def main() -> None:
    """Poll S3 at a bounded interval; ECS restarts the worker after fatal failures."""
    logging.basicConfig(level=logging.INFO)
    interval = max(int(os.getenv("INGESTION_INTERVAL_SECONDS", "3600")), 300)
    while True:
        count = run_once()
        logger.info("memory ingestion complete: %s transcripts", count)
        time.sleep(interval)


if __name__ == "__main__":
    main()
