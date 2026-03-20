from mcp.server import MCPServer

from common.ports import PORTS
from common.runtime import serve
from data.tools import register

mcp = MCPServer(
    "data",
    instructions="Reads user profile data and agent-run records from Postgres.",
)
register(mcp)

if __name__ == "__main__":
    # From mcp-servers/: python -m data.server
    serve(mcp, PORTS["data"])
