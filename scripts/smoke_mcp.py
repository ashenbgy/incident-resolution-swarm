#!/usr/bin/env python3
"""Verify all three MCP domains advertise and execute their required tools."""

from __future__ import annotations

import asyncio

from app.mcp.action_server import create_server as action_server
from app.mcp.observability_server import create_server as observability_server
from app.mcp.ticketing_server import create_server as ticketing_server

SERVERS = {
    "ticketing": (ticketing_server, "get_employee_clearance", {"employee_id": "EMP-0010"}),
    "observability": (
        observability_server,
        "query_service_health",
        {"service": "redis-cluster"},
    ),
    "action": (
        action_server,
        "execute_remediation",
        {
            "action": "restart_service",
            "target": "redis-cluster",
            "clearance": 4,
            "approved": False,
        },
    ),
}


async def main() -> None:
    for name, (factory, tool, arguments) in SERVERS.items():
        server = factory()
        advertised = {item.name for item in await server.list_tools()}
        if tool not in advertised:
            raise RuntimeError(f"{name} server did not advertise {tool}")
        result = await server.call_tool(tool, arguments)
        content = result[0] if isinstance(result, tuple) else result
        if not content:
            raise RuntimeError(f"{name} tool returned no result")
        print(f"{name}: ok ({', '.join(sorted(advertised))})")


if __name__ == "__main__":
    asyncio.run(main())
