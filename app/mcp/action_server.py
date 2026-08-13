"""Action MCP server with allowlist, clearance, and explicit approval gates."""

from app.config import settings
from app.mcp.common import database
from app.tools import ActionTools

tools = ActionTools(database(), settings.allow_remediation)


def execute_remediation(action: str, target: str, clearance: int, approved: bool = False) -> dict:
    return tools.execute(action, target, clearance, approved)


def create_server():
    """Build the action MCP transport with its approval-gated mutation tool."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise SystemExit("Install the 'mcp' package to run this server") from exc
    server = FastMCP("zuucrew-actions")
    server.tool()(execute_remediation)
    return server


def main() -> None:
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
