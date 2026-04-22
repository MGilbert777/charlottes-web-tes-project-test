"""ChaseSQL Agent — Divide-and-Conquer NL2SQL with post-processing.

This agent generates BigQuery SQL using a two-phase approach inspired by
Google's ChaseSQL algorithm:

Phase 1 (Divide & Conquer): An LLM decomposes the natural language question
    into sub-questions, writes SQL fragments, and assembles the final query.

Phase 2 (Post-processing): The generated SQL is transpiled/validated via
    sqlglot and corrected if needed.

The agent exposes the same interface as the original sql_agent (pydantic-ai
Agent with SQLGenerationResponse output) so it's a drop-in replacement.
"""

import json
import os
import re
from typing import Any, Dict, List

from pydantic_ai import Agent, RunContext

from src.bigquery.client import BigQueryClient
from src.config import settings, model
from src.models.core import SQLGenerationResponse

from .dc_prompt_template import DC_PROMPT_TEMPLATE
from .sql_postprocessor import (
    parse_sql_from_response,
    postprocess_sql,
    validate_bigquery_sql,
)

# ---------------------------------------------------------------------------
# System prompt: wraps ChaseSQL DC approach into a pydantic-ai agent
# ---------------------------------------------------------------------------

CHASE_SYSTEM_PROMPT = (
    "You are a ChaseSQL agent — an expert BigQuery analyst that uses a "
    "Divide-and-Conquer strategy to translate natural language into SQL.\n\n"
    "Workflow:\n"
    "1. Call `get_schema` to understand the available tables and columns.\n"
    "2. Call `lookup_schema_context` for tables that look relevant — especially "
    "pre-computed/analytical tables. The semantic descriptions will tell you what "
    "each column means and whether it already contains the metrics the user wants.\n"
    "3. **IMPORTANT**: If a pre-computed table already contains the requested metrics "
    "(e.g., PoP growth rates, CtC percentages, revenue_per_event), write a simple "
    "SELECT against that table. Do NOT recompute from raw fact tables what has "
    "already been materialized.\n"
    "4. Call `generate_sql_dc` with the user's question to produce a candidate query "
    "using the Divide-and-Conquer prompt.\n"
    "5. Call `validate_and_fix` to check the candidate SQL and auto-correct if needed.\n"
    "6. Return the final SQLGenerationResponse.\n\n"
    "Rules:\n"
    "- ONLY generate SELECT / WITH...SELECT queries.\n"
    "- Always validate before returning.\n"
    "- Prefer pre-computed analytical tables over complex CTEs when available.\n"
    "- If validation fails after correction, set is_valid=False and explain the error.\n"
    "- NEVER use backslash escapes in SQL strings."
)

# ---------------------------------------------------------------------------
# Agent definition
# ---------------------------------------------------------------------------

chase_sql_agent = Agent(
    model,
    output_type=SQLGenerationResponse,
    deps_type=BigQueryClient,
    system_prompt=CHASE_SYSTEM_PROMPT,
)


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@chase_sql_agent.tool
def get_schema(ctx: RunContext[BigQueryClient]) -> str:
    """Get the BigQuery dataset schema — tables, columns, types, and semantic descriptions."""
    schema_summary = ctx.deps.get_schema_summary()

    # Append semantic context for all known tables
    current_dir = os.path.dirname(os.path.abspath(__file__))
    context_path = os.path.join(current_dir, "..", "..", "schema_context.json")
    try:
        with open(context_path, "r") as f:
            context = json.load(f)
        if context:
            schema_summary += "\n\n--- Semantic Column Descriptions ---\n"
            for table_name, info in context.items():
                schema_summary += f"\n## {table_name}: {info.get('description', '')}\n"
                for col, desc in info.get("columns", {}).items():
                    schema_summary += f"  - {col}: {desc}\n"
    except Exception:
        pass  # Schema context is optional

    return schema_summary


@chase_sql_agent.tool
def generate_sql_dc(ctx: RunContext[BigQueryClient], question: str) -> str:
    """Generate SQL using the Divide-and-Conquer prompt strategy.

    Returns the raw LLM response containing the SQL inside ```sql``` markers.
    The SQL still needs validation — call `validate_and_fix` next.
    """
    schema = ctx.deps.get_schema_summary()

    prompt = DC_PROMPT_TEMPLATE.format(
        SCHEMA=schema,
        QUESTION=question,
        PROJECT_ID=settings.project_id,
        DATASET=settings.dataset_name,
    )

    # We call ourselves (the same underlying model) with the DC prompt.
    # pydantic-ai doesn't support nested agent.run inside a tool easily,
    # so we use the Google GenAI SDK directly for this one-shot generation.
    from google import genai
    from google.genai.types import GenerateContentConfig

    client = genai.Client(vertexai=True, project=settings.project_id, location="us-central1")

    response = client.models.generate_content(
        model=settings.model_name,
        contents=prompt,
        config=GenerateContentConfig(
            temperature=0.5,
        ),
    )

    raw_response = response.text
    # Extract and post-process the SQL
    sql = postprocess_sql(
        raw_response,
        project_id=settings.project_id,
        dataset=settings.dataset_name,
    )
    return sql


@chase_sql_agent.tool
def validate_and_fix(ctx: RunContext[BigQueryClient], sql: str) -> str:
    """Validate SQL via BigQuery dry run. If invalid, attempt auto-correction.

    Returns a JSON object with keys: sql, valid, error (if any).
    """
    # First, try sqlglot static analysis
    is_valid_syntax, syntax_error = validate_bigquery_sql(sql)
    if not is_valid_syntax:
        # Try to fix via transpilation
        sql = postprocess_sql(
            sql,
            project_id=settings.project_id,
            dataset=settings.dataset_name,
            do_transpile=True,
        )

    # Now do a real BigQuery dry run
    result = ctx.deps.dry_run(sql)
    if result["valid"]:
        return json.dumps({
            "sql": sql,
            "valid": True,
            "bytes_processed": result.get("total_bytes_processed"),
        })

    # Dry run failed — attempt LLM-based correction
    error_msg = result.get("error", "Unknown error")
    corrected_sql = _attempt_correction(sql, error_msg, ctx.deps)

    if corrected_sql and corrected_sql != sql:
        result2 = ctx.deps.dry_run(corrected_sql)
        if result2["valid"]:
            return json.dumps({
                "sql": corrected_sql,
                "valid": True,
                "bytes_processed": result2.get("total_bytes_processed"),
                "note": "Auto-corrected after initial validation failure.",
            })

    return json.dumps({
        "sql": sql,
        "valid": False,
        "error": error_msg,
    })


@chase_sql_agent.tool
def get_distinct_values(
    ctx: RunContext[BigQueryClient], table_name: str, column_name: str, limit: int = 10
) -> List[Any]:
    """Get distinct values for a column. Useful for checking filter values."""
    if not re.match(r'^[a-zA-Z0-9_.-]+$', table_name):
        raise ValueError("Invalid table name.")
    if not re.match(r'^[a-zA-Z0-9_-]+$', column_name):
        raise ValueError("Invalid column name.")

    fq_table = table_name
    if "." not in table_name:
        fq_table = f"`{settings.project_id}.{settings.dataset_name}.{table_name}`"

    sql = f"SELECT DISTINCT {column_name} FROM {fq_table} LIMIT {limit}"
    try:
        df = ctx.deps.execute_query(sql)
        return df[column_name].tolist()
    except Exception as e:
        return [f"Error: {e}"]


@chase_sql_agent.tool
def lookup_schema_context(ctx: RunContext[BigQueryClient], table_name: str) -> str:
    """Lookup semantic descriptions for a table from the schema context file."""
    current_dir = os.path.dirname(os.path.abspath(__file__))
    file_path = os.path.join(current_dir, "..", "..", "schema_context.json")

    try:
        with open(file_path, "r") as f:
            context = json.load(f)
        if table_name in context:
            return json.dumps(context[table_name], indent=2)
        else:
            return f"No context found for table: {table_name}"
    except FileNotFoundError:
        return "Schema context file not found."
    except Exception as e:
        return f"Error reading schema context: {e}"


# ---------------------------------------------------------------------------
# Internal helper — LLM-based SQL correction
# ---------------------------------------------------------------------------

CORRECTION_PROMPT = """You are an expert BigQuery SQL debugger.

The following SQL query has an error:

```sql
{sql}
```

The error is:
{error}

Database schema:
{schema}

Fix the SQL to be valid BigQuery syntax. Only return the corrected SQL inside ```sql ... ``` markers. Do not change table/column names or literals — only fix syntax issues."""


def _attempt_correction(sql: str, error: str, bq_client: BigQueryClient) -> str | None:
    """Use the LLM to attempt to correct an invalid SQL query."""
    try:
        schema = bq_client.get_schema_summary()
        prompt = CORRECTION_PROMPT.format(sql=sql, error=error, schema=schema)

        from google import genai
        from google.genai.types import GenerateContentConfig

        client = genai.Client(vertexai=True, project=settings.project_id, location="us-central1")

        response = client.models.generate_content(
            model=settings.model_name,
            contents=prompt,
            config=GenerateContentConfig(temperature=0.1),
        )

        corrected = parse_sql_from_response(response.text)
        return corrected if corrected else None
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("ChaseSQL correction failed: %s", e)
        return None
