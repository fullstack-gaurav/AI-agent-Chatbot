from mcp.server import MCPServer

from common.ports import PORTS
from common.runtime import serve
from model.tools import register

mcp = MCPServer(
    "model",
    instructions="Reads model-call history from the llm_message table.",
)
register(mcp)

if __name__ == "__main__":
    serve(mcp, PORTS["model"])
