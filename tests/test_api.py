"""ASGI integration tests for the deployed HTTP path."""

import unittest
from dataclasses import replace
from pathlib import Path

try:
    import httpx
    import pytest
except ImportError as exc:  # standard-library-only smoke suite
    raise unittest.SkipTest("API test dependencies are not installed") from exc

import app.api as api_module
from app.config import settings
from app.factory import build_swarm


@pytest.mark.asyncio
async def test_console_health_and_incident_flow(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    local_config = replace(
        settings,
        database_path=tmp_path / "api.db",
        memory_path=tmp_path / "memory",
        qdrant_url="",
        allow_remediation=True,
    )
    monkeypatch.setattr(api_module, "build_swarm", lambda: build_swarm(local_config))
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    transport = httpx.ASGITransport(app=api_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        console = await client.get("/")
        health = await client.get("/health")
        incident = await client.post(
            "/v1/incidents",
            json={"message": "Redis is out of memory and down", "employee_id": "EMP-0010",
                  "session_id": "api-approval"},
        )
        low_clearance = await client.post(
            "/v1/incidents/api-approval/approve", json={"employee_id": "EMP-0001"}
        )
        approved = await client.post(
            "/v1/incidents/api-approval/approve", json={"employee_id": "EMP-0010"}
        )

    assert console.status_code == 200
    assert "INCIDENT COMMAND CONSOLE" in console.text
    assert "Diagnostic evidence" in console.text
    assert "Actions &amp; approval" in console.text
    assert health.json()["status"] == "healthy"
    payload = incident.json()
    assert incident.status_code == 200
    assert payload["agent_path"] == ["L1_triage", "L2_investigator", "L3_resolution"]
    assert "runbooks/redis-oom.md" in payload["response"]
    assert low_clearance.status_code == 403
    assert approved.status_code == 200
    assert approved.json()["status"] == "executed"
