"""SQLite adapter for the supplied five-domain operations dataset."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any


class OperationsDatabase:
    """Provide parameterized, bounded access to the mock operations database."""

    def __init__(self, path: Path, source_sql: Path | None = None) -> None:
        self.path = path
        if not path.exists() and source_sql:
            self.initialize(source_sql)

    def initialize(self, source_sql: Path) -> None:
        """Initialize SQLite from the supplied portable seed SQL."""
        if not source_sql.exists():
            raise FileNotFoundError(f"Seed SQL not found: {source_sql}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        try:
            # The supplied seed targets PostgreSQL; SQLite supports the remaining
            # schema but not ``DROP TABLE ... CASCADE``.
            seed = source_sql.read_text(encoding="utf-8").replace(" CASCADE;", ";")
            connection.executescript(seed)
            connection.commit()
        except Exception:
            connection.close()
            self.path.unlink(missing_ok=True)
            raise
        finally:
            if connection:
                connection.close()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def query(self, sql: str, parameters: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        """Execute a trusted parameterized query and return dictionaries."""
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(sql, parameters).fetchall()]

    def execute(self, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        """Execute a trusted mutation and return affected row count."""
        with self.connect() as connection:
            cursor = connection.execute(sql, parameters)
            return cursor.rowcount
