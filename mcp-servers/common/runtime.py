from mcp.server import MCPServer


def serve(mcp: MCPServer, port: int) -> None:
    mcp.run(transport="streamable-http", host="0.0.0.0", port=port)
