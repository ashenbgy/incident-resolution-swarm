"""Structured state passed between specialist agents."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal, TypedDict
from uuid import uuid4

TicketType = Literal[
    "access_identity", "asset_provisioning", "service_degradation", "critical_outage"
]
Severity = Literal["low", "medium", "high", "critical"]


class IncidentGraphState(TypedDict, total=False):
    """LangGraph schema: every field transferred between L1, L2, and L3."""

    message: str
    employee_id: str | None
    session_id: str
    ticket_type: TicketType | None
    severity: Severity | None
    service: str | None
    asset: str | None
    evidence: list[dict[str, Any]]
    memories: list[dict[str, Any]]
    runbooks: list[dict[str, Any]]
    proposed_actions: list[str]
    executed_actions: list[dict[str, Any]]
    agent_path: list[str]
    response: str
    status: str
    retries: int
    cache_hit: bool
    requires_human: bool
    metadata: dict[str, Any]


@dataclass(slots=True)
class IncidentState:
    message: str
    employee_id: str | None = None
    session_id: str = field(default_factory=lambda: str(uuid4()))
    ticket_type: TicketType | None = None
    severity: Severity | None = None
    service: str | None = None
    asset: str | None = None
    evidence: list[dict[str, Any]] = field(default_factory=list)
    memories: list[dict[str, Any]] = field(default_factory=list)
    runbooks: list[dict[str, Any]] = field(default_factory=list)
    proposed_actions: list[str] = field(default_factory=list)
    executed_actions: list[dict[str, Any]] = field(default_factory=list)
    agent_path: list[str] = field(default_factory=list)
    response: str = ""
    status: str = "new"
    retries: int = 0
    cache_hit: bool = False
    requires_human: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable state snapshot."""
        return asdict(self)
