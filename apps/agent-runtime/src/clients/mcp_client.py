from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Mapping, Protocol

import anyio
from mcp import Client

from execution.retry import RetryPolicy, bounded_timeout, retry_async


class MCPClientError(RuntimeError):
    """The MCP connection or protocol request failed."""

@dataclass(frozen=True)
class MCPTool:
    name: str
    title: str | None
    description: str | None
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class MCPToolResult:
    content: list[dict[str, Any]]
    structured_content: dict[str, Any] | None
    is_error: bool


class MCPCatalog(Protocol):
    async def list_tools(self) -> list[MCPTool]: ...

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
    ) -> MCPToolResult: ...


class MCPClient:

    def __init__(
        self,
        server_url: str,
        timeout: float = 20.0,
        retry_policy: RetryPolicy = RetryPolicy(),
    ):
        self.server_url = server_url
        self.timeout = timeout
        self.retry_policy = retry_policy

    async def list_tools(self) -> list[MCPTool]:
        return await retry_async(
            self._list_tools_once,
            self.retry_policy,
            "mcp.list_tools",
        )

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
    ) -> MCPToolResult:
        if not name.strip():
            raise ValueError("Tool name cannot be empty")

        return await retry_async(
            lambda: self._call_tool_once(name, arguments),
            self.retry_policy,
            f"mcp.call_tool[{name}]",
        )

    async def _list_tools_once(self) -> list[MCPTool]:
        tools: list[MCPTool] = []
        cursor: str | None = None
        timeout = bounded_timeout(self.timeout)

        try:
            with anyio.fail_after(timeout):
                async with Client(self.server_url) as client:
                    while True:
                        page = await client.list_tools(cursor=cursor)
                        tools.extend(
                            MCPTool(
                                name=tool.name,
                                title=tool.title,
                                description=tool.description,
                                input_schema=tool.input_schema,
                            )
                            for tool in page.tools
                        )
                        if page.next_cursor is None:
                            return tools
                        cursor = page.next_cursor
        except Exception as exc:
            raise MCPClientError(
                f"Failed to list tools from MCP server {self.server_url!r}"
            ) from exc

    async def _call_tool_once(
        self,
        name: str,
        arguments: Mapping[str, Any] | None,
    ) -> MCPToolResult:
        timeout = bounded_timeout(self.timeout)
        try:
            with anyio.fail_after(timeout):
                async with Client(self.server_url) as client:
                    result = await client.call_tool(name, dict(arguments or {}))
        except Exception as exc:
            raise MCPClientError(
                f"Failed to call tool {name!r} on MCP server {self.server_url!r}"
            ) from exc

        return MCPToolResult(
            content=[block.model_dump(mode="json") for block in result.content],
            structured_content=result.structured_content,
            is_error=result.is_error,
        )
