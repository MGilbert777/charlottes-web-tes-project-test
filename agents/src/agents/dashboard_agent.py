"""Dashboard Orchestrator Agent — intent-routed multi-agent system.

Architecture:
  User Query
       │
       ▼
  Intent Classifier  (fast structured output — no tools)
       │
  ┌────┴────┬──────────────┬────────────┬───────────────┐
  ▼         ▼              ▼            ▼               ▼
DATA_QA  VISUALIZATION  ANALYTICAL  VIZ_REFINEMENT  CONVERSATIONAL
  │         │              │            │               │
  ▼         ▼              ▼            ▼               ▼
ChaseSQL  ChaseSQL      ChaseSQL    Reuse data      Direct LLM
  │         │              │            │
  ▼         ▼              ▼            ▼
Text     Viz Agent     Viz Agent    Viz Agent
Answer   → Chart       + Text       → Chart
"""

from pydantic_ai import Agent, RunContext
from src.agents.chase_sql import chase_sql_agent as sql_agent
from src.agents.viz_agent import viz_agent
from src.agents.intent_classifier import intent_classifier
from src.bigquery.client import BigQueryClient
from src.superset.client import SupersetClient
from src.superset.vega_to_superset import vega_to_superset_config, build_export_request
from src.models.core import (
    IntentClassification,
    SQLGenerationResponse,
    VizGenerationResponse,
    DashboardState,
    DataFrameWrapper,
)
from src.config import settings, model
from typing import Callable, Dict, Any, List, Optional
from dataclasses import dataclass, field

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------


def safe_to_markdown(df: pd.DataFrame, **kwargs) -> str:
    """df.to_markdown() with a fallback when tabulate is missing."""
    try:
        return df.to_markdown(**kwargs)
    except ImportError:
        return df.to_string(**kwargs)


def profile_dataframe(df: pd.DataFrame) -> Dict[str, Any]:
    """Build a lightweight statistical profile of a DataFrame for the LLM.

    Returns column-level stats (dtype, cardinality, min/max/mean for numerics,
    sample values for strings) instead of raw rows — dramatically reduces token
    usage while giving the viz agent enough context to choose encodings.
    """
    profile: Dict[str, Any] = {"row_count": len(df), "columns": {}}
    for col in df.columns:
        series = df[col]
        info: Dict[str, Any] = {"dtype": str(series.dtype)}
        try:
            nunique = series.nunique()
        except TypeError:
            # Column contains unhashable types (e.g., dicts from BQ STRUCT).
            # Convert to strings for profiling.
            series = df[col] = series.apply(
                lambda v: str(v) if isinstance(v, dict) else v
            )
            nunique = series.nunique()
        info["cardinality"] = nunique

        if pd.api.types.is_numeric_dtype(series):
            info["min"] = series.min() if not series.empty else None
            info["max"] = series.max() if not series.empty else None
            info["mean"] = round(float(series.mean()), 2) if not series.empty else None
            for k in ("min", "max", "mean"):
                v = info[k]
                if isinstance(v, (np.integer, np.floating)):
                    info[k] = v.item()
        elif pd.api.types.is_datetime64_any_dtype(series):
            info["min"] = str(series.min())
            info["max"] = str(series.max())
        else:
            samples = series.dropna().unique()[:5].tolist()
            info["sample_values"] = [str(v) for v in samples]

        profile["columns"][col] = info
    return profile


# ---------------------------------------------------------------------------
# Deps
# ---------------------------------------------------------------------------


@dataclass
class DashboardDeps:
    bq_client: BigQueryClient
    superset_client: Optional[SupersetClient] = None
    dataframes: Dict[str, DataFrameWrapper] = field(default_factory=dict)
    last_sql: Optional[str] = None
    last_profile: Optional[Dict[str, Any]] = None
    on_status: Optional[Callable[[str], None]] = None

    def update_status(self, msg: str):
        if self.on_status:
            self.on_status(msg)


# ---------------------------------------------------------------------------
# Orchestrator Agent
# ---------------------------------------------------------------------------

ORCHESTRATOR_SYSTEM_PROMPT = """\
You are a Dashboard Orchestrator Agent that routes user requests through the
appropriate pipeline based on a pre-classified intent.

You will receive the user's query along with an intent classification in the
format: [INTENT: <type>] [HINT: <sql_hint>] <original query>

**Routing rules by intent:**

### data_qa
The user wants a factual answer. Use `query_and_answer` to run SQL and produce
a text summary. Do NOT generate a chart. Set `text_answer` with a clear,
concise answer and set `current_chart_spec` to null.

### visualization
The user wants a chart. Use `query_and_visualize` to run SQL and create a chart.
Set `current_chart_spec` with the chart spec. Set `text_answer` to null.

### analytical
The user wants BOTH insight AND a chart. Use `query_analyze_and_visualize`
which runs SQL, generates a text insight, AND creates a supporting chart.
Set BOTH `text_answer` and `current_chart_spec`.

### viz_refinement
The user wants to change the current chart without new SQL. Use
`regenerate_visualization`. Keep `current_sql` from the previous state.

### conversational
The user is chatting, asking about capabilities, or exploring schema.
Use `explore_schema` if they ask about tables/columns, otherwise just answer
directly. Set `follow_up_question` with your response. No SQL or chart needed.

**Always fill the DashboardState model:**
- `current_query`: the user's original prompt
- `current_sql`: SQL generated (if any), or previous SQL for refinements
- `current_chart_spec`: chart spec dict (if any), or null
- `current_chart_library`: 'altair' when a chart is generated
- `current_data`: EMPTY list [] (data is injected automatically)
- `text_answer`: text response for data_qa / analytical intents
- `intent`: the classified intent string
- `follow_up_question`: only for conversational or error cases
- `suggested_followups`: ALWAYS provide 2-3 natural follow-up questions the user might ask next, based on the current query and results. Make them specific and actionable. Examples: if user asked about revenue, suggest "How does revenue break down by region?" or "Show revenue trend over the last 12 months".
- `reasoning_steps`: List 3-5 short bullet points explaining how you processed the request. E.g. ["Classified as data_qa intent", "Generated SQL aggregating total revenue", "Executed query: 1 row returned", "Formatted as direct answer"]

### Superset Integration
When the user asks to create charts or dashboards **in Superset**, use the `superset_*`
tools. These interact with a live Apache Superset instance via MCP:
- `superset_list_datasets` — find available Superset datasets
- `superset_create_chart` — create a chart from a dataset
- `superset_create_dashboard` — assemble charts into a dashboard
- `superset_list_charts` / `superset_list_dashboards` — browse existing items
- `superset_execute_sql` — run SQL via Superset's SQL Lab
- `superset_get_instance_info` — check databases and instance status

If Superset is not configured (no client), inform the user and fall back to
local visualization with the standard tools.
"""

dashboard_agent = Agent(
    model,
    deps_type=DashboardDeps,
    output_type=DashboardState,
    system_prompt=ORCHESTRATOR_SYSTEM_PROMPT,
)


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@dashboard_agent.tool
async def query_and_answer(
    ctx: RunContext[DashboardDeps], prompt: str, sql_hint: str = ""
) -> Dict[str, Any]:
    """Run SQL to answer a data question and return a text summary.

    Use for data_qa intent — produces a text answer, no chart.
    The sql_hint helps the SQL agent optimise the query shape.
    """
    enriched_prompt = prompt
    if sql_hint:
        enriched_prompt = f"{prompt}\n[SQL hint: generate a query shaped for {sql_hint}]"

    ctx.deps.update_status("🔍 Generating SQL for your question...")
    result = await sql_agent.run(enriched_prompt, deps=ctx.deps.bq_client)
    sql_resp: SQLGenerationResponse = result.output

    if not sql_resp.is_valid:
        ctx.deps.update_status("⚠️ Query validation failed")
        return {
            "error": f"Failed to generate a valid query: {sql_resp.explanation}",
            "status": "needs_clarification",
        }

    ctx.deps.update_status("⚡ Executing query...")
    try:
        df = ctx.deps.bq_client.execute_query(sql_resp.sql)
        profile = profile_dataframe(df)

        ctx.deps.dataframes["current"] = DataFrameWrapper(df=df, name="current")
        ctx.deps.last_sql = sql_resp.sql
        ctx.deps.last_profile = profile
        ctx.deps.update_status(f"✅ Got {len(df)} rows")

        # Build text answer from the data
        if len(df) == 1 and len(df.columns) <= 3:
            # Single-row result — format as direct answer
            row = df.iloc[0]
            answer_parts = [f"**{col}**: {row[col]}" for col in df.columns]
            text_answer = " | ".join(answer_parts)
        elif len(df) <= 10:
            # Small table — render as markdown
            text_answer = safe_to_markdown(df, index=False)
        else:
            # Larger result — summarise
            text_answer = (
                f"Query returned **{len(df)} rows** across {len(df.columns)} columns.\n\n"
                f"**Preview (first 5 rows):**\n{safe_to_markdown(df.head(5), index=False)}"
            )

        return {
            "sql": sql_resp.sql,
            "text_answer": text_answer,
            "profile": profile,
            "status": "success",
        }
    except Exception as e:
        return {"error": f"Execution failed: {e}", "status": "error"}


@dashboard_agent.tool
async def query_and_visualize(
    ctx: RunContext[DashboardDeps], prompt: str, sql_hint: str = ""
) -> Dict[str, Any]:
    """Run SQL and create a chart. Use for visualization intent.

    The sql_hint helps produce chart-friendly data (e.g. time series, grouped).
    """
    enriched_prompt = prompt
    if sql_hint:
        enriched_prompt = (
            f"{prompt}\n"
            f"[SQL hint: generate a query shaped for charting — {sql_hint}. "
            f"Include a reasonable ORDER BY for time series or ranking.]"
        )

    ctx.deps.update_status("🔍 Generating SQL for visualization...")
    result = await sql_agent.run(enriched_prompt, deps=ctx.deps.bq_client)
    sql_resp: SQLGenerationResponse = result.output

    if not sql_resp.is_valid:
        ctx.deps.update_status("⚠️ Query validation failed")
        return {
            "error": f"Failed to generate a valid query: {sql_resp.explanation}",
            "status": "needs_clarification",
        }

    ctx.deps.update_status("⚡ Executing query...")
    try:
        df = ctx.deps.bq_client.execute_query(sql_resp.sql)
        profile = profile_dataframe(df)

        ctx.deps.dataframes["current"] = DataFrameWrapper(df=df, name="current")
        ctx.deps.last_sql = sql_resp.sql
        ctx.deps.last_profile = profile
        ctx.deps.update_status(f"✅ Got {len(df)} rows — generating chart...")

        # Generate chart
        viz_prompt = f"User Request: {prompt}\nData Profile: {profile}"
        viz_result = await viz_agent.run(viz_prompt)
        viz_resp: VizGenerationResponse = viz_result.output
        ctx.deps.update_status("✅ Chart ready")

        return {
            "sql": sql_resp.sql,
            "chart_spec": viz_resp.chart_spec,
            "library": viz_resp.library,
            "explanation": viz_resp.explanation,
            "profile": profile,
            "status": "success",
        }
    except Exception as e:
        return {"error": f"Execution failed: {e}", "status": "error"}


@dashboard_agent.tool
async def query_analyze_and_visualize(
    ctx: RunContext[DashboardDeps], prompt: str, sql_hint: str = ""
) -> Dict[str, Any]:
    """Run SQL, produce a text insight, AND create a supporting chart.

    Use for analytical intent — the user wants understanding, not just a number
    or just a picture.
    """
    enriched_prompt = prompt
    if sql_hint:
        enriched_prompt = (
            f"{prompt}\n"
            f"[SQL hint: generate a query shaped for analysis — {sql_hint}. "
            f"Include grouping/ordering that supports both summary and charting.]"
        )

    ctx.deps.update_status("🔍 Generating SQL for analysis...")
    result = await sql_agent.run(enriched_prompt, deps=ctx.deps.bq_client)
    sql_resp: SQLGenerationResponse = result.output

    if not sql_resp.is_valid:
        ctx.deps.update_status("⚠️ Query validation failed")
        return {
            "error": f"Failed to generate a valid query: {sql_resp.explanation}",
            "status": "needs_clarification",
        }

    ctx.deps.update_status("⚡ Executing query...")
    try:
        df = ctx.deps.bq_client.execute_query(sql_resp.sql)
        profile = profile_dataframe(df)

        ctx.deps.dataframes["current"] = DataFrameWrapper(df=df, name="current")
        ctx.deps.last_sql = sql_resp.sql
        ctx.deps.last_profile = profile
        ctx.deps.update_status(f"✅ Got {len(df)} rows — analyzing & charting...")

        # Generate text insight from the data
        if len(df) <= 20:
            summary_data = safe_to_markdown(df, index=False)
        else:
            summary_data = (
                f"Data has {len(df)} rows. First 10:\n"
                f"{safe_to_markdown(df.head(10), index=False)}"
            )

        # Generate chart
        viz_prompt = (
            f"User Request: {prompt}\n"
            f"Data Profile: {profile}\n"
            f"Note: This is an analytical query — choose a chart that reveals "
            f"trends, comparisons, or patterns in the data."
        )
        viz_result = await viz_agent.run(viz_prompt)
        viz_resp: VizGenerationResponse = viz_result.output
        ctx.deps.update_status("✅ Analysis complete")

        return {
            "sql": sql_resp.sql,
            "text_answer": (
                f"**Analysis of: {prompt}**\n\n"
                f"{summary_data}\n\n"
                f"*Chart: {viz_resp.explanation or 'See visualization below.'}*"
            ),
            "chart_spec": viz_resp.chart_spec,
            "library": viz_resp.library,
            "explanation": viz_resp.explanation,
            "profile": profile,
            "status": "success",
        }
    except Exception as e:
        return {"error": f"Execution failed: {e}", "status": "error"}


@dashboard_agent.tool
async def regenerate_visualization(
    ctx: RunContext[DashboardDeps],
    refinement_prompt: str,
) -> Dict[str, Any]:
    """Re-generate ONLY the chart using existing data. Use for viz_refinement intent."""
    if not ctx.deps.last_profile:
        return {
            "error": "No existing data to refine. Ask a data question first.",
            "status": "error",
        }

    ctx.deps.update_status("🎨 Refining chart (reusing existing data)...")
    viz_prompt = (
        f"User Request: {refinement_prompt}\n"
        f"Data Profile: {ctx.deps.last_profile}"
    )

    result = await viz_agent.run(viz_prompt)
    viz_resp: VizGenerationResponse = result.output
    ctx.deps.update_status("✅ Chart updated")

    return {
        "chart_spec": viz_resp.chart_spec,
        "library": viz_resp.library,
        "explanation": viz_resp.explanation,
        "sql": ctx.deps.last_sql,
        "status": "success",
    }


@dashboard_agent.tool
async def explore_schema(ctx: RunContext[DashboardDeps]) -> str:
    """Get the dataset schema for conversational/exploratory queries."""
    ctx.deps.update_status("📋 Loading schema...")
    schema = ctx.deps.bq_client.get_schema_summary()
    ctx.deps.update_status("✅ Schema loaded")
    return schema


# ---------------------------------------------------------------------------
# Superset Tools
# ---------------------------------------------------------------------------


@dashboard_agent.tool
async def superset_list_datasets(ctx: RunContext[DashboardDeps]) -> Dict[str, Any]:
    """List available datasets in Superset."""
    if not ctx.deps.superset_client:
        return {"error": "Superset client not configured"}
    ctx.deps.update_status("📊 Listing Superset datasets...")
    result = await ctx.deps.superset_client.call_tool("list_datasets", {"request": {}})
    ctx.deps.update_status("✅ Datasets loaded")
    return result


@dashboard_agent.tool
async def superset_create_chart(
    ctx: RunContext[DashboardDeps],
    dataset_id: int,
    chart_config: Dict[str, Any],
    chart_name: str = "",
    save: bool = True,
) -> Dict[str, Any]:
    """Create a chart in Superset using generate_chart.

    chart_config should follow Superset's chart configuration format with
    viz_type, metrics, groupby, etc.
    """
    if not ctx.deps.superset_client:
        return {"error": "Superset client not configured"}
    ctx.deps.update_status(f"📈 Creating chart in Superset...")
    request = {"dataset_id": dataset_id, "config": chart_config}
    if chart_name:
        request["chart_name"] = chart_name
    if save:
        request["save"] = True
    result = await ctx.deps.superset_client.call_tool("generate_chart", {"request": request})
    ctx.deps.update_status("✅ Chart created in Superset")
    return result


@dashboard_agent.tool
async def superset_create_dashboard(
    ctx: RunContext[DashboardDeps],
    title: str,
    chart_ids: List[int],
) -> Dict[str, Any]:
    """Create a dashboard in Superset from existing chart IDs."""
    if not ctx.deps.superset_client:
        return {"error": "Superset client not configured"}
    ctx.deps.update_status(f"🖼️ Creating dashboard '{title}' in Superset...")
    result = await ctx.deps.superset_client.call_tool(
        "generate_dashboard", {"request": {"dashboard_title":title, "chart_ids": chart_ids}}
    )
    ctx.deps.update_status("✅ Dashboard created in Superset")
    return result


@dashboard_agent.tool
async def superset_list_charts(ctx: RunContext[DashboardDeps]) -> Dict[str, Any]:
    """List existing charts in Superset."""
    if not ctx.deps.superset_client:
        return {"error": "Superset client not configured"}
    result = await ctx.deps.superset_client.call_tool("list_charts", {"request": {}})
    return result


@dashboard_agent.tool
async def superset_list_dashboards(ctx: RunContext[DashboardDeps]) -> Dict[str, Any]:
    """List existing dashboards in Superset."""
    if not ctx.deps.superset_client:
        return {"error": "Superset client not configured"}
    result = await ctx.deps.superset_client.call_tool("list_dashboards", {"request": {}})
    return result


@dashboard_agent.tool
async def superset_execute_sql(
    ctx: RunContext[DashboardDeps],
    database_id: int,
    sql: str,
    schema: str = "",
) -> Dict[str, Any]:
    """Execute SQL in Superset's SQL Lab."""
    if not ctx.deps.superset_client:
        return {"error": "Superset client not configured"}
    ctx.deps.update_status("⚡ Running SQL in Superset...")
    request: Dict[str, Any] = {"database_id": database_id, "sql": sql}
    if schema:
        request["schema"] = schema
    result = await ctx.deps.superset_client.call_tool("execute_sql", {"request": request})
    ctx.deps.update_status("✅ SQL executed")
    return result


@dashboard_agent.tool
async def superset_get_instance_info(ctx: RunContext[DashboardDeps]) -> Dict[str, Any]:
    """Get Superset instance info — databases, counts, current user."""
    if not ctx.deps.superset_client:
        return {"error": "Superset client not configured"}
    return await ctx.deps.superset_client.call_tool("get_instance_info", {"request": {}})


@dashboard_agent.tool
async def export_charts_to_superset(
    ctx: RunContext[DashboardDeps],
    charts: List[Dict[str, Any]],
    dashboard_title: str = "",
) -> Dict[str, Any]:
    """Export local Vega-Lite charts to Superset and optionally create a dashboard.

    Each chart dict should have:
      - title: chart name
      - vega_spec: the Vega-Lite spec (dict or JSON string)
      - executed_sql: the SQL query that produced the chart data

    For each chart, a virtual dataset is created from its SQL, then a Superset
    chart is created bound to that dataset. No manual dataset selection needed.
    If dashboard_title is provided, a Superset dashboard is created from the charts.
    """
    import re

    if not ctx.deps.superset_client:
        return {"error": "Superset client not configured"}

    ctx.deps.update_status(f"📤 Exporting {len(charts)} charts to Superset...")
    created_chart_ids = []
    errors = []

    for i, chart in enumerate(charts):
        title = chart.get("title", f"Chart {i + 1}")
        vega_spec = chart.get("vega_spec", {})
        sql = chart.get("executed_sql", "")
        ctx.deps.update_status(f"📈 Creating chart {i + 1}/{len(charts)}: {title}")

        if not sql:
            errors.append({"chart": title, "error": "No SQL query — cannot create dataset"})
            continue

        try:
            # 1. Create virtual dataset from SQL
            import time
            base_name = re.sub(r"[^a-zA-Z0-9_]", "_", title.lower()).strip("_")
            suffix = str(int(time.time()))[-6:]
            ds_name = (base_name[:53] + "_" + suffix) if base_name else f"chart_{suffix}"
            ds_result = ctx.deps.superset_client.create_virtual_dataset(
                sql=sql, table_name=ds_name, database_id=1, schema="gendash_dataset",
            )
            if ds_result.get("error"):
                errors.append({"chart": title, "error": f"Dataset: {ds_result['error']}"})
                continue

            dataset_id = ds_result["id"]

            # 2. Create chart bound to virtual dataset
            request = build_export_request(
                vega_spec=vega_spec,
                dataset_id=dataset_id,
                chart_name=title,
                save=True,
            )
            result = await ctx.deps.superset_client.call_tool("generate_chart", request)
            if isinstance(result, dict) and result.get("chart", {}).get("id"):
                created_chart_ids.append(result["chart"]["id"])
            elif isinstance(result, dict) and (result.get("chart_id") or result.get("id")):
                created_chart_ids.append(result.get("chart_id") or result["id"])
            else:
                errors.append({"chart": title, "error": str(result)})
        except Exception as e:
            errors.append({"chart": title, "error": str(e)})

    # Create dashboard if requested and we have charts
    dashboard_result = None
    if dashboard_title and created_chart_ids:
        ctx.deps.update_status(f"🖼️ Creating dashboard '{dashboard_title}'...")
        dashboard_result = await ctx.deps.superset_client.call_tool(
            "generate_dashboard",
            {"request": {"dashboard_title": dashboard_title, "chart_ids": created_chart_ids}},
        )

    ctx.deps.update_status("✅ Export complete")
    return {
        "created_chart_ids": created_chart_ids,
        "errors": errors,
        "dashboard": dashboard_result,
        "status": "success" if not errors else "partial",
    }


# ---------------------------------------------------------------------------
# Top-level runner: classify intent then invoke orchestrator
# ---------------------------------------------------------------------------


async def run_with_intent_routing(
    user_prompt: str,
    deps: DashboardDeps,
    message_history=None,
) -> "RunResult":
    """Classify intent, inject routing hint, and run the orchestrator agent.

    This is the main entry point called from the UI instead of
    dashboard_agent.run() directly.

    Returns the same RunResult as dashboard_agent.run().
    """
    # Phase 1: Classify intent (fast, no tools)
    deps.update_status("🧠 Classifying intent...")
    intent_result = await intent_classifier.run(user_prompt)
    classification: IntentClassification = intent_result.output
    deps.update_status(
        f"🎯 Intent: **{classification.intent}** — {classification.reasoning}"
    )

    # Phase 2: Inject routing hint into the prompt for the orchestrator
    routed_prompt = (
        f"[INTENT: {classification.intent}]"
        f"{f' [HINT: {classification.sql_hint}]' if classification.sql_hint else ''}"
        f" {user_prompt}"
    )

    # Phase 3: Run the orchestrator with the routed prompt
    result = await dashboard_agent.run(
        routed_prompt,
        deps=deps,
        message_history=message_history,
    )

    # Ensure intent is set on the output
    if result.output and not result.output.intent:
        result.output.intent = classification.intent

    # Prepend classification reasoning step
    if result.output:
        classification_step = f"Intent: **{classification.intent}** — {classification.reasoning}"
        result.output.reasoning_steps = [classification_step] + (result.output.reasoning_steps or [])

    return result
