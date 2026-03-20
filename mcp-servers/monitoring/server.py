from mcp.server import MCPServer

from common.ports import PORTS
from common.runtime import serve
from monitoring.tools import register

mcp = MCPServer(
    "monitoring",
    instructions="Reports whether a named service is healthy.",
)
register(mcp)

if __name__ == "__main__":
    # From mcp-servers/: python -m monitoring.server
    serve(mcp, PORTS["monitoring"])
