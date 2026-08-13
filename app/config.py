"""Environment-backed application configuration without import-time side effects."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _boolean(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True, slots=True)
class Settings:
    app_env: str = os.getenv("APP_ENV", "development")
    database_path: Path = Path(os.getenv("DATABASE_PATH", "./zuucrew.db"))
    source_sql_path: Path = Path(os.getenv("SOURCE_SQL_PATH", "./data/zuucrew_ops.sql"))
    transcripts_path: Path = Path(os.getenv("TRANSCRIPTS_PATH", "./data/historical_transcripts"))
    memory_path: Path = Path(os.getenv("MEMORY_PATH", "./memory_store"))
    aws_region: str = os.getenv("AWS_REGION", "ap-south-1")
    s3_bucket: str = os.getenv("S3_BUCKET", "")
    s3_prefix: str = os.getenv("S3_PREFIX", "historical-transcripts/")
    qdrant_url: str = os.getenv("QDRANT_URL", "")
    langfuse_host: str = os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com")
    max_tool_retries: int = int(os.getenv("MAX_TOOL_RETRIES", "3"))
    allow_remediation: bool = _boolean("ALLOW_REMEDIATION")


settings = Settings()
