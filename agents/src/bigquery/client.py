import re
import json
import asyncio
from typing import Any, Dict
from contextlib import asynccontextmanager

import pandas as pd
from google.cloud import bigquery
from mcp.client.streamable_http import streamablehttp_client
from mcp.client.session import ClientSession

from src.config import settings


class BigQueryClient:
    """Client for the BigQuery MCP Toolbox (HTTP-native) + direct SDK for dry-run.

    Query execution is proxied through Google's MCP Toolbox so the agent talks
    to a reusable, shared MCP endpoint. Dry-run uses the BigQuery Python SDK
    directly because Toolbox does not expose a dry-run tool (BigQuery's
    dryRun flag is a job-config concern, not a SQL statement).
    """

    def __init__(self):
        self.project_id = settings.project_id
        self.dataset_name = settings.dataset_name
        self.toolbox_url = settings.toolbox_url
        self._bq = bigquery.Client(project=self.project_id)

    @asynccontextmanager
    async def _session(self):
        """Open a short-lived MCP session against the Toolbox HTTP endpoint."""
        async with streamablehttp_client(self.toolbox_url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session

    async def _call_execute_sql(self, sql: str) -> list[dict]:
        """Call Toolbox's `execute_sql` tool and return parsed rows.

        Toolbox emits one MCP content block per row (each a JSON object), not a
        single JSON array — so we collect across blocks.
        """
        async with self._session() as session:
            result = await session.call_tool("execute_sql", {"sql": sql})
            rows: list[dict] = []
            for block in result.content:
                if not hasattr(block, "text"):
                    continue
                parsed = json.loads(block.text)
                if isinstance(parsed, list):
                    rows.extend(parsed)
                elif isinstance(parsed, dict):
                    rows.append(parsed)
            return rows

    def _run_async(self, coro):
        """Run an async coroutine from a sync caller (Streamlit is sync)."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                return pool.submit(asyncio.run, coro).result()
        return asyncio.run(coro)

    def get_schema_summary(self) -> str:
        """Return a string summary of the dataset schema for the LLM prompt."""
        sql = (
            f"SELECT table_name, column_name, data_type, is_nullable "
            f"FROM `{self.project_id}.{self.dataset_name}.INFORMATION_SCHEMA.COLUMNS` "
            f"ORDER BY table_name, ordinal_position"
        )
        rows = self._run_async(self._call_execute_sql(sql))

        summary = [f"Dataset: {self.dataset_name}"]
        current_table = None
        for row in rows:
            table = row["table_name"]
            if table != current_table:
                summary.append(f"\nTable: {table}")
                current_table = table
            mode = "NULLABLE" if row["is_nullable"] == "YES" else "REQUIRED"
            summary.append(f"  - {row['column_name']}: {row['data_type']} ({mode})")

        return "\n".join(summary)

    @staticmethod
    def _sanitize_sql(sql: str) -> str:
        return sql.replace("\\'", "'")

    def execute_query(self, sql: str) -> pd.DataFrame:
        """Read-only guarded execution via MCP Toolbox."""
        sql = self._sanitize_sql(sql)
        normalized_sql = re.sub(r'\s+', ' ', sql).strip().lower()

        if not (normalized_sql.startswith("select") or normalized_sql.startswith("with")):
            raise ValueError("GuardedExecutor Error: Only SELECT queries are allowed.")

        forbidden_keywords = [
            "insert", "update", "delete", "create", "drop", "alter",
            "truncate", "grant", "revoke", "merge", "call",
        ]
        for kw in forbidden_keywords:
            if re.search(r'\b' + kw + r'\b', normalized_sql):
                raise ValueError(f"GuardedExecutor Error: Query contains forbidden keyword: '{kw}'")

        rows = self._run_async(self._call_execute_sql(sql))
        df = pd.DataFrame(rows)
        # Unwrap {"value": "..."} wrappers that Toolbox may emit for DATE/TIMESTAMP.
        for col in df.columns:
            if len(df) > 0 and isinstance(df[col].iloc[0], dict) and "value" in df[col].iloc[0]:
                df[col] = df[col].apply(lambda v: v["value"] if isinstance(v, dict) else v)
        return df

    def dry_run(self, sql: str) -> Dict[str, Any]:
        """Validate SQL via BigQuery dry-run (SDK direct, no MCP round-trip)."""
        sql = self._sanitize_sql(sql)
        try:
            job_config = bigquery.QueryJobConfig(dry_run=True, use_query_cache=False)
            job = self._bq.query(sql, job_config=job_config)
            return {
                "valid": True,
                "total_bytes_processed": int(job.total_bytes_processed or 0),
                "referenced_tables": [
                    f"{t.project}.{t.dataset_id}.{t.table_id}"
                    for t in (job.referenced_tables or [])
                ],
            }
        except Exception as e:
            return {"valid": False, "error": str(e)}
