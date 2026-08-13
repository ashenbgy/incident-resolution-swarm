"""ASGI integration tests for the deployed HTTP path."""

import unittest

try:
    import httpx
    import pytest
except ImportError as exc:  # standard-library-only smoke suite
    raise unittest.SkipTest("API test dependencies are not installed") from exc

from app.api import app


@pytest.mark.asyncio
async def test_console_health_and_incident_flow() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        console = await client.get("/")
        health = await client.get("/health")
        incident = await client.post(
            "/v1/incidents",
            json={"message": "Redis is out of memory and down", "employee_id": "EMP-0010"},
        )

    assert console.status_code == 200
    assert "INCIDENT COMMAND CONSOLE" in console.text
    assert health.json()["status"] == "healthy"
    payload = incident.json()
    assert incident.status_code == 200
    assert payload["agent_path"] == ["L1_triage", "L2_investigator", "L3_resolution"]
    assert "runbooks/redis-oom.md" in payload["response"]
