from mcp.server import MCPServer

from common.ports import PORTS
from common.runtime import serve
from operations.tools import register

mcp = MCPServer(
    "operations",
    instructions="Reads current run status from agentrun_events.",
)
register(mcp)

if __name__ == "__main__":
    # From mcp-servers/: python -m operations.server
    serve(mcp, PORTS["operations"])
