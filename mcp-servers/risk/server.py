from mcp.server import MCPServer

from common.ports import PORTS
from common.runtime import serve
from risk.tools import register

mcp = MCPServer(
    "risk",
    instructions="Finds failed runs and runs waiting for human approval.",
)
register(mcp)

if __name__ == "__main__":
    # From mcp-servers/: python -m risk.server
    serve(mcp, PORTS["risk"])
