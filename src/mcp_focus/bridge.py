"""Serve the reviewed subset through a single persistent upstream session."""

from mcp import Client
from mcp.server import Server, ServerRequestContext
from mcp.server.stdio import stdio_server
from mcp.types import (
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
    TextContent,
    Tool,
)


async def discover(client: Client) -> dict[str, Tool]:
    catalog = {}
    seen = set()
    cursor = None
    while True:
        page = await client.list_tools(cursor=cursor)
        for tool in page.tools:
            if not tool.name.strip() or tool.name in catalog:
                raise ValueError(f"Invalid or duplicate upstream tool name: {tool.name!r}")
            catalog[tool.name] = tool
        cursor = page.next_cursor
        if cursor is None:
            return catalog
        if cursor in seen:
            raise ValueError("Upstream tool list repeated a pagination cursor")
        seen.add(cursor)


def failure(message: str) -> CallToolResult:
    return CallToolResult(is_error=True, content=[TextContent(type="text", text=message)])


def focused_server(client: Client, tools: list[Tool]) -> Server:
    selected = {tool.name for tool in tools}

    async def list_tools(
        ctx: ServerRequestContext, params: PaginatedRequestParams | None,
    ) -> ListToolsResult:
        return ListToolsResult(tools=tools)

    async def call_tool(ctx: ServerRequestContext, params: CallToolRequestParams) -> CallToolResult:
        if params.name not in selected:
            return failure(f"Tool {params.name!r} is outside this profile.")
        if params.task is not None:
            return failure("This profile supports synchronous tool calls only.")
        return await client.call_tool(
            params.name, params.arguments, input_responses=params.input_responses,
            request_state=params.request_state,
        )

    return Server("mcp-focus", version="0.1.0", on_list_tools=list_tools, on_call_tool=call_tool)


async def serve(client: Client, tools: list[Tool]) -> None:
    server = focused_server(client, tools)
    async with stdio_server() as (incoming, outgoing):
        await server.run(incoming, outgoing, server.create_initialization_options())
