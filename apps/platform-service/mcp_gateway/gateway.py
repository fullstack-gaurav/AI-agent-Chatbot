import logging
import os

from mcp import Client
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, Tool

logger = logging.getLogger(__name__)

SERVERS = {
    "monitoring": "http://127.0.0.1:8082/mcp",
    "data": "http://127.0.0.1:8083/mcp",
    "model": "http://127.0.0.1:8084/mcp",
    "operations": "http://127.0.0.1:8085/mcp",
    "risk": "http://127.0.0.1:8086/mcp",
}


def server_urls():
    raw = os.environ.get("MCP_SERVERS", "").strip()
    if not raw:
        return dict(SERVERS)

    urls = {}
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        name, _, url = item.partition("=")
        name, url = name.strip(), url.strip()
        if not name or not url:
            raise ValueError(f"MCP server entry must be name=url, got {item!r}")
        urls[name] = url
    return urls


async def fetch_tools():
    tools = []
    urls = {}
    failures = []

    for name, url in server_urls().items():
        try:
            async with Client(url) as client:
                cursor = None
                while True:
                    page = await client.list_tools(cursor=cursor)
                    for tool in page.tools:
                        if tool.name in urls:
                            raise RuntimeError(f"Tool {tool.name} is already provided by another server")
                        urls[tool.name] = url
                        tools.append(tool)
                    if page.next_cursor is None:
                        break
                    cursor = page.next_cursor
        except RuntimeError:
            raise
        except Exception as exc:
            logger.warning("MCP server %s is down: %s", name, exc)
            failures.append(name)

    if not tools and failures:
        raise RuntimeError(f"No MCP servers responded: {', '.join(failures)}")
    return tools, urls


class Gateway(MCPServer):
    def __init__(self):
        super().__init__(
            "platform-mcp-gateway",
            instructions="Forwards each tool call to the MCP server that owns it.",
        )
        self._catalog: tuple[list[Tool], dict[str, str]] | None = None

    async def load(self) -> tuple[list[Tool], dict[str, str]]:
        if self._catalog is None:
            self._catalog = await fetch_tools()
        return self._catalog

    async def list_tools(self):
        tools, _ = await self.load()
        return [
            Tool(
                name=tool.name,
                title=tool.title,
                description=tool.description,
                input_schema=tool.input_schema or {},
            )
            for tool in tools
        ]

    async def call_tool(self, name, arguments, context=None):
        _, urls = await self.load()
        url = urls.get(name)
        if url is None:
            raise ToolError(f"No MCP server provides tool {name}")
        try:
            async with Client(url) as client:
                result = await client.call_tool(name, arguments or {})
        except Exception as exc:
            raise ToolError(str(exc)) from exc
        return CallToolResult(
            content=result.content,
            structured_content=result.structured_content,
            is_error=result.is_error,
        )


def build_gateway() -> Gateway:
    return Gateway()


def build_gateway_app(gateway: Gateway):
    return gateway.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        host="0.0.0.0",
    )
