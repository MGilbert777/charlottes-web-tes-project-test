import os
import json
import pytest
from mcp.client.stdio import stdio_client, StdioServerParameters
from mcp.client.session import ClientSession

# Path to locally built BigQuery MCP server
MCP_SERVER_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "infra", "bigquery-mcp-server")
MCP_SERVER_ENTRY = os.path.join(MCP_SERVER_DIR, "dist", "index.js")

PROJECT_ID = os.environ.get("PROJECT_ID", "quantum-theorem-492518-e1")

SERVER_PARAMS = StdioServerParameters(
    command="node",
    args=[MCP_SERVER_ENTRY, "--project-id", PROJECT_ID],
)


@pytest.mark.asyncio
async def test_list_tools():
    """Verify the MCP server exposes the 'query' tool."""
    async with stdio_client(SERVER_PARAMS) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools_result = await session.list_tools()

            assert tools_result is not None
            assert len(tools_result.tools) > 0

            tool_names = [t.name for t in tools_result.tools]
            print(f"\nTools: {tool_names}")
            assert "query" in tool_names


@pytest.mark.asyncio
async def test_list_resources():
    """Verify the MCP server lists dataset/table resources."""
    async with stdio_client(SERVER_PARAMS) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            resources_result = await session.list_resources()

            assert resources_result is not None
            assert len(resources_result.resources) > 0

            for r in resources_result.resources:
                print(f"  Resource: {r.uri} — {r.name}")
                assert str(r.uri).startswith("bigquery://")


@pytest.mark.asyncio
async def test_read_resource_schema():
    """Verify we can read a table schema via a resource URI."""
    async with stdio_client(SERVER_PARAMS) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            resources_result = await session.list_resources()
            assert len(resources_result.resources) > 0

            first = resources_result.resources[0]
            content_result = await session.read_resource(first.uri)

            assert content_result is not None
            assert len(content_result.contents) > 0

            text = content_result.contents[0].text
            print(f"\nSchema for {first.name}:\n{text[:500]}")
            schema = json.loads(text)
            assert isinstance(schema, list)
            assert len(schema) > 0


@pytest.mark.asyncio
async def test_query_tool():
    """Verify the 'query' tool can execute a simple SQL query."""
    async with stdio_client(SERVER_PARAMS) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("query", {"sql": "SELECT 1 AS test_col"})

            assert result is not None
            assert len(result.content) > 0

            data = json.loads(result.content[0].text)
            print(f"\nQuery result: {data}")
            assert isinstance(data, list)
            assert data[0]["test_col"] == 1


@pytest.mark.asyncio
async def test_dry_run_valid_query():
    """Verify the native dry_run tool validates a correct query."""
    async with stdio_client(SERVER_PARAMS) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            result = await session.call_tool("dry_run", {"sql": "SELECT 1 AS col"})

            assert result is not None
            data = json.loads(result.content[0].text)
            print(f"\nDry run (valid): {data}")
            assert data["valid"] is True
            assert "totalBytesProcessed" in data


@pytest.mark.asyncio
async def test_dry_run_invalid_query():
    """Verify the native dry_run tool detects an invalid query."""
    async with stdio_client(SERVER_PARAMS) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            result = await session.call_tool(
                "dry_run",
                {"sql": "SELECT * FROM nonexistent_dataset.nonexistent_table"},
            )

            assert result is not None
            data = json.loads(result.content[0].text)
            print(f"\nDry run (invalid): {data}")
            assert data["valid"] is False
            assert "error" in data
