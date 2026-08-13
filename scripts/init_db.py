#!/usr/bin/env python3
"""Initialize the local operations database from the provided SQL seed."""

from app.config import settings
from app.database import OperationsDatabase

if __name__ == "__main__":
    OperationsDatabase(settings.database_path, settings.source_sql_path)
    print(f"Database ready: {settings.database_path}")

