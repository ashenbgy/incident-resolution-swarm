"""Ticketing MCP server exposing business-record queries."""

from app.mcp.common import database
from app.tools import TicketingTools

tools = TicketingTools(database())


def get_employee_clearance(employee_id: str) -> dict | None:
    return tools.employee_clearance(employee_id)


def search_incident_history(query: str, limit: int = 5) -> list[dict]:
    return tools.recent_incidents(query, limit)


def lookup_asset(identifier: str) -> list[dict]:
    """Find a company asset by inventory ID or exact device name."""
    return tools.asset(identifier)


def list_employee_assets(employee_id: str) -> list[dict]:
    """List equipment assigned to the reporting employee."""
    return tools.assets_for_employee(employee_id)


def create_server():
    """Build the ticketing MCP transport and register its bounded tools."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise SystemExit("Install the 'mcp' package to run this server") from exc
    server = FastMCP("zuucrew-ticketing")
    server.tool()(get_employee_clearance)
    server.tool()(search_incident_history)
    server.tool()(lookup_asset)
    server.tool()(list_employee_assets)
    return server


def main() -> None:
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
