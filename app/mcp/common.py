"""MCP compatibility utilities."""

from app.config import settings
from app.database import OperationsDatabase


def database() -> OperationsDatabase:
    return OperationsDatabase(settings.database_path, settings.source_sql_path)

