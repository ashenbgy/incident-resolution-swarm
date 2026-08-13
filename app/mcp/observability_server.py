"""Observability MCP server exposing mock metrics and logs."""

from app.mcp.common import database
from app.tools import ObservabilityTools

tools = ObservabilityTools(database())


def query_service_health(service: str | None = None) -> dict:
    return tools.service_health(service)


def query_metrics(service: str | None = None) -> dict:
    return tools.metrics(service)


def query_logs(service: str | None, query: str) -> dict:
    return tools.logs(service, query)


def create_server():
    """Build the observability MCP transport and register read-only tools."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise SystemExit("Install the 'mcp' package to run this server") from exc
    server = FastMCP("zuucrew-observability")
    for tool in (query_service_health, query_metrics, query_logs):
        server.tool()(tool)
    return server


def main() -> None:
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
