"""Three bounded MCP-style tool domains: ticketing, observability, and action."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, ClassVar

from app.database import OperationsDatabase
from app.memory import similarity


class TicketingTools:
    """Read employee, asset, ticket, service, and incident records."""

    def __init__(self, database: OperationsDatabase) -> None:
        self.database = database

    def employee_clearance(self, employee_id: str) -> dict[str, Any] | None:
        rows = self.database.query(
            "SELECT id, name, role, division_id, clearance_level, is_active FROM employees WHERE id = ?",
            (employee_id,),
        )
        return rows[0] if rows else None

    def asset(self, identifier: str) -> list[dict[str, Any]]:
        return self.database.query(
            "SELECT * FROM assets_inventory WHERE id = ? OR lower(name) = lower(?) LIMIT 10",
            (identifier, identifier),
        )

    def assets_for_employee(self, employee_id: str) -> list[dict[str, Any]]:
        """List equipment assigned to an employee for provisioning workflows."""
        return self.database.query(
            "SELECT id, name, asset_type, status, location, last_health_check "
            "FROM assets_inventory WHERE owner_id = ? ORDER BY last_health_check DESC LIMIT 20",
            (employee_id,),
        )

    def recent_incidents(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        rows = self.database.query(
            "SELECT id, title, ticket_type, severity, resolution_notes, affected_service, root_cause "
            "FROM incident_history"
        )
        scored = [
            (
                similarity(
                query, " ".join(str(row.get(key, "")) for key in
                                ("title", "ticket_type", "resolution_notes", "affected_service", "root_cause"))
                ),
                row,
            )
            for row in rows
        ]
        ranked = sorted(scored, key=lambda item: item[0], reverse=True)
        return [
            {**row, "score": round(score, 4)}
            for score, row in ranked[: min(max(limit, 1), 10)]
            if score >= 0.16
        ]

    def create_ticket(self, state: Any) -> str:
        latest = self.database.query("SELECT id FROM live_tickets ORDER BY id DESC LIMIT 1")
        number = int(latest[0]["id"].split("-")[1]) + 1 if latest else 1
        ticket_id = f"TKT-{number:05d}"
        self.database.execute(
            "INSERT INTO live_tickets (id, reported_by, issue_description, ticket_type, severity, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'investigating', ?)",
            (ticket_id, state.employee_id, state.message, state.ticket_type, state.severity,
             datetime.now(UTC).isoformat()),
        )
        return ticket_id


class ObservabilityTools:
    """Expose safe mock service and infrastructure diagnostics."""

    def __init__(self, database: OperationsDatabase) -> None:
        self.database = database

    def service_health(self, service: str | None) -> dict[str, Any]:
        if not service:
            degraded = self.database.query(
                "SELECT id, name, status, version, last_deploy FROM services WHERE status != 'healthy'"
            )
            return {"scope": "all", "unhealthy_services": degraded}
        rows = self.database.query(
            "SELECT id, name, status, version, last_deploy FROM services WHERE lower(name) LIKE lower(?) LIMIT 5",
            (f"%{service}%",),
        )
        return {"scope": service, "services": rows}

    def metrics(self, service: str | None) -> dict[str, Any]:
        assets = self.database.query(
            "SELECT id, name, status, cpu_usage_percent, memory_usage_percent, location "
            "FROM assets_inventory WHERE asset_type = 'server' "
            "ORDER BY memory_usage_percent DESC LIMIT 8"
        )
        return {"service": service or "unknown", "server_metrics": assets}

    def logs(self, service: str | None, query: str) -> dict[str, Any]:
        indicators = []
        lower = query.lower()
        if "oom" in lower or "memory" in lower:
            indicators.append("kernel: process terminated by OOM killer")
        if "502" in lower or "down" in lower:
            indicators.append("upstream connect error: connection refused")
        if "slow" in lower or "latency" in lower:
            indicators.append("p95 latency exceeded service objective")
        return {"service": service or "unknown", "matches": indicators or ["no matching error signature"]}


class ActionTools:
    """Execute allowlisted mock remediations with clearance and approval gates."""

    ALLOWLIST: ClassVar[set[str]] = {
        "restart_service", "warm_cache", "reset_vpn_session", "replace_asset"
    }

    def __init__(self, database: OperationsDatabase, allow_execution: bool = False) -> None:
        self.database = database
        self.allow_execution = allow_execution

    def execute(self, action: str, target: str, clearance: int, approved: bool = False) -> dict[str, Any]:
        if action not in self.ALLOWLIST:
            return {"status": "rejected", "reason": "action_not_allowlisted", "action": action}
        required = 4 if action == "restart_service" else 2
        if clearance < required:
            return {"status": "rejected", "reason": "insufficient_clearance", "required": required}
        if not (self.allow_execution and approved):
            return {"status": "proposed", "action": action, "target": target, "requires_approval": True}
        if action == "restart_service":
            self.database.execute("UPDATE services SET status = 'healthy' WHERE name = ?", (target,))
        return {"status": "executed", "action": action, "target": target, "mock": True}
