"""Dependency assembly shared by API, CLI, tests, and voice worker."""


import os

from app.config import Settings, settings
from app.database import OperationsDatabase
from app.memory import MemoryStore, QdrantMemoryStore
from app.orchestrator import IncidentSwarm, llm_triage
from app.tools import ActionTools, ObservabilityTools, TicketingTools


def build_swarm(config: Settings = settings) -> IncidentSwarm:
    """Construct the incident swarm from environment-resolved dependencies."""
    database = OperationsDatabase(config.database_path, config.source_sql_path)
    memory = (
        QdrantMemoryStore(config.memory_path, config.qdrant_url, os.getenv("QDRANT_API_KEY", ""))
        if config.qdrant_url else MemoryStore(config.memory_path)
    )
    return IncidentSwarm(
        ticketing=TicketingTools(database),
        observability=ObservabilityTools(database),
        actions=ActionTools(database, config.allow_remediation),
        memory=memory,
        trace_dir=config.memory_path / "traces",
        max_retries=config.max_tool_retries,
        model_triage=llm_triage if os.getenv("OPENAI_API_KEY") else None,
    )
