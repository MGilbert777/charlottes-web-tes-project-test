"""Superset MCP client — connects to Superset's built-in MCP server.

The Superset MCP server exposes tools for charts, dashboards, datasets,
SQL execution, and schema discovery.  It can run in two modes:

  1. **streamable-http** (remote): ``superset mcp run --host 0.0.0.0 --port 5008``
     → connect via ``SupersetClient(base_url="http://host:5008/mcp")``

  2. **stdio** (local): ``python -m superset.mcp_service``
     → connect via ``SupersetClient(mode="stdio", ...)``

This module wraps either transport behind the same async context-manager
interface used by ``BigQueryClient``.
"""

import json
import asyncio
import logging
import re
from typing import Any, Dict, List, Optional
from contextlib import asynccontextmanager
from urllib.parse import urlparse

import httpx
from mcp.client.session import ClientSession

from src.config import settings

logger = logging.getLogger(__name__)

# Default Superset MCP endpoint when port-forwarded locally
DEFAULT_SUPERSET_MCP_URL = "http://localhost:5008/mcp"


class SupersetClient:
    """Thin MCP client for the Superset MCP server."""

    def __init__(
        self,
        base_url: str = DEFAULT_SUPERSET_MCP_URL,
        superset_username: str = "admin",
        superset_password: str = "admin",
    ):
        self.base_url = base_url
        self.superset_username = superset_username
        self.superset_password = superset_password
        self._tools_cache: Optional[List[Dict[str, Any]]] = None

    @asynccontextmanager
    async def _session(self):
        """Open a short-lived MCP session over streamable-http."""
        from mcp.client.streamable_http import streamablehttp_client

        async with streamablehttp_client(self.base_url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session

    async def list_tools(self) -> List[Dict[str, Any]]:
        """List all available MCP tools from the Superset server."""
        async with self._session() as session:
            result = await session.list_tools()
            tools = []
            for tool in result.tools:
                tools.append({
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.inputSchema if hasattr(tool, "inputSchema") else {},
                })
            self._tools_cache = tools
            return tools

    async def call_tool(self, tool_name: str, arguments: Dict[str, Any] = None) -> Any:
        """Call a Superset MCP tool and return the parsed result."""
        async with self._session() as session:
            result = await session.call_tool(tool_name, arguments or {})
            for block in result.content:
                if hasattr(block, "text"):
                    try:
                        return json.loads(block.text)
                    except json.JSONDecodeError:
                        return block.text
            return None

    def _run_async(self, coro):
        """Run an async coroutine from sync context."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                return pool.submit(asyncio.run, coro).result()
        else:
            return asyncio.run(coro)

    # ----- Convenience sync wrappers -----
    # All tools except health_check require a "request" wrapper object.

    def health_check(self) -> Any:
        """Check if the Superset MCP server is healthy."""
        return self._run_async(self.call_tool("health_check"))

    def get_instance_info(self) -> Any:
        """Get Superset instance info including current user and stats."""
        return self._run_async(self.call_tool("get_instance_info", {"request": {}}))

    def list_datasets(self) -> Any:
        """List available datasets."""
        return self._run_async(self.call_tool("list_datasets", {"request": {}}))

    def get_dataset_info(self, dataset_id: int) -> Any:
        """Get detailed info about a dataset including columns and metrics."""
        return self._run_async(
            self.call_tool("get_dataset_info", {"request": {"id": dataset_id}})
        )

    def execute_sql(self, database_id: int, sql: str, schema: str = None) -> Any:
        """Execute SQL via Superset's SQL Lab."""
        req: Dict[str, Any] = {"database_id": database_id, "sql": sql}
        if schema:
            req["schema"] = schema
        return self._run_async(self.call_tool("execute_sql", {"request": req}))

    def list_charts(self) -> Any:
        """List charts."""
        return self._run_async(self.call_tool("list_charts", {"request": {}}))

    def list_dashboards(self) -> Any:
        """List dashboards."""
        return self._run_async(self.call_tool("list_dashboards", {"request": {}}))

    def generate_chart(self, dataset_id: int, config: Dict[str, Any], **kwargs) -> Any:
        """Generate a chart in Superset."""
        req = {"dataset_id": dataset_id, "config": config, **kwargs}
        return self._run_async(self.call_tool("generate_chart", {"request": req}))

    def generate_dashboard(self, title: str, chart_ids: List[int]) -> Any:
        """Generate a dashboard from chart IDs."""
        return self._run_async(
            self.call_tool("generate_dashboard", {"request": {"dashboard_title": title, "chart_ids": chart_ids}})
        )

    def get_schema(self, resource_type: str, resource_id: int = None) -> Any:
        """Get schema metadata for a resource type."""
        req: Dict[str, Any] = {"model_type": resource_type}
        if resource_id is not None:
            req["resource_id"] = resource_id
        return self._run_async(self.call_tool("get_schema", {"request": req}))

    # ----- REST API methods (for operations not available via MCP) -----

    @property
    def _rest_base_url(self) -> str:
        """Superset REST API base URL.

        If ``SUPERSET_REST_URL`` (``settings.superset_rest_url``) is set it
        wins — needed when the MCP sidecar runs on a different host/service
        than the Superset webserver. Otherwise derive from the MCP URL host
        and assume the webserver is on port 8088 on the same host.
        """
        if settings.superset_rest_url:
            return settings.superset_rest_url.rstrip("/")
        parsed = urlparse(self.base_url)
        rest_port = 8088 if parsed.port == 5008 else (parsed.port or 8088)
        return f"{parsed.scheme}://{parsed.hostname}:{rest_port}"

    def _get_rest_auth_headers(self) -> Dict[str, str]:
        """Get JWT + CSRF tokens for Superset REST API calls."""
        base = self._rest_base_url
        with httpx.Client(base_url=base, timeout=15) as client:
            # Login for JWT
            resp = client.post(
                "/api/v1/security/login",
                json={
                    "username": self.superset_username,
                    "password": self.superset_password,
                    "provider": "db",
                    "refresh": True,
                },
            )
            resp.raise_for_status()
            token = resp.json()["access_token"]

            # Get CSRF token (needs cookies from same session)
            csrf_resp = client.get(
                "/api/v1/security/csrf_token/",
                headers={"Authorization": f"Bearer {token}"},
            )
            csrf_resp.raise_for_status()
            csrf_token = csrf_resp.json()["result"]

            return {
                "Authorization": f"Bearer {token}",
                "X-CSRFToken": csrf_token,
                "Referer": base + "/",
            }, dict(client.cookies)

    def create_virtual_dataset(
        self, sql: str, table_name: str, database_id: int = 1, schema: str = ""
    ) -> Dict[str, Any]:
        """Create a virtual (SQL-based) dataset in Superset via REST API.

        Returns dict with 'id' and 'table_name' on success,
        or dict with 'error' on failure.
        """
        base = self._rest_base_url
        try:
            headers, cookies = self._get_rest_auth_headers()
            with httpx.Client(base_url=base, timeout=30, cookies=cookies) as client:
                resp = client.post(
                    "/api/v1/dataset/",
                    headers={**headers, "Content-Type": "application/json"},
                    json={
                        "database": database_id,
                        "schema": schema,
                        "table_name": table_name,
                        "sql": sql,
                        "is_managed_externally": False,
                    },
                )
                if resp.status_code in (200, 201):
                    data = resp.json().get("data", resp.json())
                    return {
                        "id": data.get("id"),
                        "table_name": data.get("table_name", table_name),
                    }
                else:
                    return {"error": resp.text[:500]}
        except Exception as e:
            return {"error": str(e)}
