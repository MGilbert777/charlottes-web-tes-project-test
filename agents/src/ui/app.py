import asyncio
import copy
import json
import logging
import os
import tempfile
import streamlit as st
import pandas as pd

logger = logging.getLogger(__name__)
from src.agents.dashboard_agent import dashboard_agent, DashboardDeps, run_with_intent_routing
from src.bigquery.client import BigQueryClient
from src.superset.client import SupersetClient
from src.config import settings
from src.models.core import DashboardState, DataFrameWrapper
from src.report import Plot, DataTable, Markdown, Group, Select, Page, save_report
from src.db import init_db, UserRepo, WorkspaceRepo, SessionRepo, MessageRepo, SavedChartRepo, DashboardRepo


def clean_vega_spec(spec) -> dict:
    """Parse, deep-clean, and strip None values from a Vega-Lite spec."""
    if isinstance(spec, str):
        spec = json.loads(spec)
    spec = deep_parse_json_strings(dict(spec))
    # Remove None values from encoding (causes 'NoneType is not iterable')
    enc = spec.get("encoding")
    if isinstance(enc, dict):
        spec["encoding"] = {k: v for k, v in enc.items() if v is not None}
    return spec


def deep_parse_json_strings(obj):
    """Recursively parse any JSON strings found as values in a dict."""
    if isinstance(obj, dict):
        return {k: deep_parse_json_strings(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [deep_parse_json_strings(v) for v in obj]
    if isinstance(obj, str):
        try:
            parsed = json.loads(obj)
            if isinstance(parsed, (dict, list)):
                return deep_parse_json_strings(parsed)
        except (json.JSONDecodeError, ValueError):
            pass
    return obj


def build_report(state: DashboardState) -> bytes:
    """Build an HTML report from the current dashboard state."""
    chart_spec = clean_vega_spec(state.current_chart_spec)
    data_block = DataTable(state.current_data, label="Data")
    viz_block = Plot(
        spec=chart_spec,
        data=state.current_data,
        label="Chart",
        interactive=True,
        linked_table_id=data_block.id,
    )

    blocks = [Markdown(f"**Query:** {state.current_query}")]
    if state.current_sql:
        blocks.append(Markdown(f"```sql\n{state.current_sql}\n```"))
    blocks.append(Select(viz_block, data_block, label="Results"))

    page = Page(*blocks, title="GenDash Report")
    tmp = tempfile.NamedTemporaryFile(suffix=".html", delete=False)
    try:
        save_report(page, path=tmp.name, title="GenDash Report")
        with open(tmp.name, "rb") as f:
            return f.read()
    finally:
        os.unlink(tmp.name)


def build_dashboard_report(dashboard: dict, charts: list) -> bytes:
    """Build an HTML report from a saved dashboard and its charts."""
    blocks = []
    for chart in charts:
        spec = clean_vega_spec(chart["vega_spec"])
        blocks.append(Plot(spec=spec, label=chart["title"]))
        if chart.get("executed_sql"):
            blocks.append(Markdown(f"```sql\n{chart['executed_sql']}\n```"))

    page = Page(*blocks, title=dashboard["title"])
    tmp = tempfile.NamedTemporaryFile(suffix=".html", delete=False)
    try:
        save_report(page, path=tmp.name, title=dashboard["title"])
        with open(tmp.name, "rb") as f:
            return f.read()
    finally:
        os.unlink(tmp.name)


# ---------------------------------------------------------------------------
# App init
# ---------------------------------------------------------------------------

st.set_page_config(layout="wide", page_title=settings.app_title)


@st.cache_resource
def get_bq_client():
    return BigQueryClient()


@st.cache_resource
def setup_db():
    """Initialize SQLite (in-memory for MVP) and seed a default user/workspace."""
    conn = init_db(":memory:")
    user = UserRepo.create("default@gendash.local", role="Admin", conn=conn)
    workspace = WorkspaceRepo.create("Default Workspace", owner_id=user["id"], conn=conn)
    return conn, user, workspace


bq_client = get_bq_client()
db_conn, current_user, current_workspace = setup_db()


# ---------------------------------------------------------------------------
# View mode: "chat" (default) or "dashboard"
# ---------------------------------------------------------------------------

if "view_mode" not in st.session_state:
    st.session_state.view_mode = "chat"
if "viewing_dashboard_id" not in st.session_state:
    st.session_state.viewing_dashboard_id = None


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------

def get_or_create_session():
    """Get the active session or create a new one."""
    if "session_id" not in st.session_state or st.session_state.session_id is None:
        session = SessionRepo.create(
            workspace_id=current_workspace["id"],
            user_id=current_user["id"],
            title="New Chat",
            conn=db_conn,
        )
        st.session_state.session_id = session["id"]
    return st.session_state.session_id


def load_messages(session_id: str):
    """Load messages from DB for the current session."""
    return MessageRepo.list_by_session(session_id, conn=db_conn)


# ---------------------------------------------------------------------------
# Sidebar — sessions, saved charts, dashboards
# ---------------------------------------------------------------------------

with st.sidebar:
    # --- Sessions ---
    st.header("Sessions")
    if st.button("+ New Chat"):
        st.session_state.session_id = None
        st.session_state.dashboard_state = DashboardState()
        st.session_state.agent_message_history = []
        st.session_state.last_deps_context = {}
        st.session_state.view_mode = "chat"
        st.session_state.viewing_dashboard_id = None
        st.rerun()

    sessions = SessionRepo.list_by_workspace(current_workspace["id"], conn=db_conn)
    for s in sessions:
        is_active = (
            st.session_state.get("session_id") == s["id"]
            and st.session_state.view_mode == "chat"
        )
        label = s["title"] or "Untitled"
        if st.button(label, key=f"sess-{s['id']}", type="primary" if is_active else "secondary"):
            st.session_state.session_id = s["id"]
            st.session_state.dashboard_state = DashboardState()
            st.session_state.agent_message_history = []
            st.session_state.last_deps_context = {}
            st.session_state.view_mode = "chat"
            st.session_state.viewing_dashboard_id = None
            st.rerun()

    # --- Saved Charts ---
    st.divider()
    st.header("Saved Charts")
    saved_charts = SavedChartRepo.list_by_workspace(current_workspace["id"], conn=db_conn)
    if not saved_charts:
        st.caption("No saved charts yet.")
    for chart in saved_charts:
        with st.expander(chart["title"]):
            if chart.get("executed_sql"):
                st.caption(f"SQL: `{chart['executed_sql'][:80]}{'...' if len(chart.get('executed_sql', '')) > 80 else ''}`")
            else:
                st.caption("No SQL")
            if st.button("Delete", key=f"del-chart-{chart['id']}", type="secondary"):
                SavedChartRepo.delete(chart["id"], conn=db_conn)
                st.rerun()

    # --- Dashboards ---
    st.divider()
    st.header("Dashboards")

    # Create new dashboard
    with st.expander("+ New Dashboard"):
        new_dash_title = st.text_input("Dashboard title", key="new_dash_title")
        if st.button("Create Dashboard", key="create_dash"):
            if new_dash_title.strip():
                DashboardRepo.create(
                    workspace_id=current_workspace["id"],
                    title=new_dash_title.strip(),
                    created_by=current_user["id"],
                    conn=db_conn,
                )
                st.success(f"Dashboard '{new_dash_title}' created!")
                st.rerun()
            else:
                st.warning("Please enter a title.")

    dashboards = DashboardRepo.list_by_workspace(current_workspace["id"], conn=db_conn)
    if not dashboards:
        st.caption("No dashboards yet.")
    for dash in dashboards:
        chart_count = len(DashboardRepo.get_charts(dash["id"], conn=db_conn))
        is_viewing = (
            st.session_state.view_mode == "dashboard"
            and st.session_state.viewing_dashboard_id == dash["id"]
        )
        btn_label = f"{dash['title']} ({chart_count} charts)"
        if st.button(btn_label, key=f"dash-{dash['id']}", type="primary" if is_viewing else "secondary"):
            st.session_state.view_mode = "dashboard"
            st.session_state.viewing_dashboard_id = dash["id"]
            st.rerun()


# ---------------------------------------------------------------------------
# Ensure active session
# ---------------------------------------------------------------------------

session_id = get_or_create_session()

if "dashboard_state" not in st.session_state:
    st.session_state.dashboard_state = DashboardState()
if "agent_message_history" not in st.session_state:
    st.session_state.agent_message_history = []
if "last_deps_context" not in st.session_state:
    st.session_state.last_deps_context = {}


def _get_superset_client() -> SupersetClient:
    return SupersetClient(
        base_url=settings.superset_mcp_url,
        superset_username=settings.superset_username,
        superset_password=settings.superset_password,
    )


def _run_superset_async(coro):
    """Run an async coroutine, handling Streamlit's event loop."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            return pool.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


def _extract_chart_id(result: dict) -> int | None:
    """Extract chart ID from MCP generate_chart response."""
    chart_obj = result.get("chart") or {}
    if isinstance(chart_obj, dict) and chart_obj.get("id"):
        return chart_obj["id"]
    return result.get("chart_id") or result.get("id")


def _extract_chart_url(result: dict) -> str:
    """Extract explore URL from MCP generate_chart response."""
    return result.get("explore_url") or ""


def _make_dataset_name(title: str) -> str:
    """Convert a chart title to a unique valid Superset dataset name."""
    import re, time
    name = re.sub(r"[^a-zA-Z0-9_]", "_", title.lower()).strip("_")
    suffix = str(int(time.time()))[-6:]
    return (name[:53] + "_" + suffix) if name else f"chart_{suffix}"


def _safe_col(name: str) -> str:
    """Sanitize a column name for Superset: replace any non-alphanumeric/underscore chars."""
    import re
    return re.sub(r"[^a-zA-Z0-9_]", "_", name).strip("_") or "col"


def _sanitize_sql_aliases(sql: str) -> tuple[str, dict[str, str]]:
    """Replace SQL column aliases that contain special characters with safe versions.

    Returns (sanitized_sql, {original_alias: safe_alias}) so the Vega-Lite spec
    can have its field names updated to match.
    """
    import re
    mapping: dict[str, str] = {}

    def replace_alias(m: re.Match) -> str:
        raw = m.group(1) or m.group(2)  # backtick or quoted alias
        safe = _safe_col(raw)
        if safe != raw:
            mapping[raw] = safe
        if m.group(1):  # was backtick-quoted
            return f"`{safe}`" if safe != raw else m.group(0)
        else:  # was double-quoted
            return f'"{safe}"' if safe != raw else m.group(0)

    # Match AS `alias` or AS "alias" (case-insensitive)
    sanitized = re.sub(
        r'\bAS\s+(?:`([^`]+)`|"([^"]+)")',
        replace_alias,
        sql,
        flags=re.IGNORECASE,
    )
    return sanitized, mapping


def _sanitize_vega_fields(spec: dict, mapping: dict[str, str]) -> dict:
    """Replace field names in a Vega-Lite encoding using the alias mapping."""
    import copy
    if not mapping:
        return spec
    spec = copy.deepcopy(spec)
    encoding = spec.get("encoding", {})
    for channel, enc in encoding.items():
        if isinstance(enc, dict) and "field" in enc:
            enc["field"] = mapping.get(enc["field"], enc["field"])
    # Handle layered specs
    for layer in spec.get("layer", []):
        for channel, enc in layer.get("encoding", {}).items():
            if isinstance(enc, dict) and "field" in enc:
                enc["field"] = mapping.get(enc["field"], enc["field"])
    return spec


def _publish_chart_to_superset(chart: dict) -> dict:
    """Publish a single chart to Superset with auto-created virtual dataset.

    Flow: executed_sql → virtual dataset → chart bound to that dataset.
    Returns {success, chart_id, dataset_id, url, error, title}.
    """
    from src.superset.vega_to_superset import build_export_request

    superset = _get_superset_client()
    title = chart.get("title", "Untitled")
    sql = chart.get("executed_sql")
    vega_spec = clean_vega_spec(chart.get("vega_spec", {}))

    if not sql:
        return {"success": False, "error": "No SQL query associated with this chart", "title": title}

    try:
        # 0. Sanitize SQL aliases and sync Vega field names
        sql, alias_mapping = _sanitize_sql_aliases(sql)
        if alias_mapping:
            logger.info("Sanitized SQL aliases: %s", alias_mapping)
            vega_spec = _sanitize_vega_fields(vega_spec, alias_mapping)

        # 1. Create virtual dataset from the chart's SQL
        ds_name = _make_dataset_name(title)
        ds_result = superset.create_virtual_dataset(
            sql=sql, table_name=ds_name, database_id=1, schema="gendash_dataset",
        )
        if ds_result.get("error"):
            return {"success": False, "error": f"Dataset creation failed: {ds_result['error']}", "title": title}

        dataset_id = ds_result["id"]

        # 2. Create chart bound to the virtual dataset
        req = build_export_request(vega_spec, dataset_id, chart_name=title, save=True)
        result = superset.generate_chart(
            dataset_id=dataset_id,
            config=req["request"]["config"],
            chart_name=title,
            save_chart=True,
        )
        if isinstance(result, dict) and result.get("success"):
            cid = _extract_chart_id(result)
            url = _extract_chart_url(result)
            return {"success": True, "chart_id": cid, "dataset_id": dataset_id, "url": url, "title": title}
        else:
            err = result.get("error", {}).get("message", str(result)) if isinstance(result, dict) else str(result)
            return {"success": False, "error": err, "title": title}
    except BaseException as e:
        # Unwrap ExceptionGroup / TaskGroup to surface the real error
        err = e
        while hasattr(err, 'exceptions') and err.exceptions:
            err = err.exceptions[0]
        msg = str(err)
        if "ConnectError" in msg or "connection attempts failed" in msg.lower():
            msg = "Cannot reach Superset MCP server — is the port-forward active?"
        return {"success": False, "error": msg, "title": title}


def _publish_to_superset(dashboard: dict, charts: list):
    """Publish all charts in a dashboard to Superset.

    For each chart: creates a virtual dataset from its SQL, then a Superset chart,
    then groups them into a Superset dashboard.
    """
    superset = _get_superset_client()
    results = []

    with st.spinner("Publishing to Superset..."):
        for chart in charts:
            r = _publish_chart_to_superset(chart)
            results.append(r)

        created_ids = [r["chart_id"] for r in results if r["success"] and r.get("chart_id")]
        dash_result = None
        if created_ids:
            dash_result = superset.generate_dashboard(dashboard["title"], created_ids)

    # --- Feedback ---
    successes = [r for r in results if r["success"]]
    failures = [r for r in results if not r["success"]]

    if successes:
        msg = f"**{len(successes)}/{len(results)} charts published to Superset**\n\n"
        for r in successes:
            url_part = f" — [Open in Superset]({r['url']})" if r.get("url") else ""
            msg += f"- {r['title']} (ID: {r['chart_id']}){url_part}\n"
        if isinstance(dash_result, dict) and dash_result.get("dashboard"):
            dash_info = dash_result["dashboard"]
            dash_url = dash_info.get("url", "")
            msg += f"\n**Dashboard:** [{dash_info.get('dashboard_title', dashboard['title'])}]({dash_url})"
        st.success(msg)

    for r in failures:
        st.error(f"Failed to publish '{r['title']}': {r['error']}")


# ============================================================================
# DASHBOARD VIEW MODE
# ============================================================================

if st.session_state.view_mode == "dashboard" and st.session_state.viewing_dashboard_id:
    dash_id = st.session_state.viewing_dashboard_id
    dashboard = DashboardRepo.get(dash_id, conn=db_conn)

    if not dashboard:
        st.error("Dashboard not found.")
        st.stop()

    dash_charts = DashboardRepo.get_charts(dash_id, conn=db_conn)

    # --- Header ---
    header_col, actions_col = st.columns([3, 1])
    with header_col:
        st.title(dashboard["title"])
        st.caption(f"Created {dashboard['created_at']}")
    with actions_col:
        st.write("")  # spacer
        col_export, col_delete = st.columns(2)
        with col_export:
            if dash_charts:
                report_html = build_dashboard_report(dashboard, dash_charts)
                st.download_button(
                    label="Export HTML",
                    data=report_html,
                    file_name=f"{dashboard['title'].replace(' ', '_').lower()}.html",
                    mime="text/html",
                    key="dash-export",
                )
        with col_delete:
            if st.button("Delete Dashboard", key="dash-delete", type="secondary"):
                DashboardRepo.delete(dash_id, conn=db_conn)
                st.session_state.view_mode = "chat"
                st.session_state.viewing_dashboard_id = None
                st.rerun()

    # --- Superset publish section ---
    if dash_charts:
        with st.expander("Publish to Superset", icon=":material/cloud_upload:"):
            charts_with_sql = [c for c in dash_charts if c.get("executed_sql")]
            charts_without_sql = [c for c in dash_charts if not c.get("executed_sql")]
            st.caption(
                f"{len(charts_with_sql)} chart(s) ready to publish"
                + (f", {len(charts_without_sql)} skipped (no SQL)" if charts_without_sql else "")
            )
            if not charts_with_sql:
                st.warning("No charts have SQL queries — nothing to publish.")
            elif st.button("Publish All Charts", key="dash-superset", type="primary"):
                _publish_to_superset(dashboard, charts_with_sql)

    st.divider()

    # --- Add chart to dashboard ---
    available_charts = SavedChartRepo.list_by_workspace(current_workspace["id"], conn=db_conn)
    existing_chart_ids = {c["id"] for c in dash_charts}
    addable = [c for c in available_charts if c["id"] not in existing_chart_ids]

    if addable:
        with st.expander("Add chart to dashboard"):
            chart_options = {c["title"]: c["id"] for c in addable}
            selected_title = st.selectbox("Select chart", list(chart_options.keys()), key="add-chart-select")
            if st.button("Add to Dashboard", key="add-chart-btn"):
                next_pos = len(dash_charts)
                DashboardRepo.add_chart(dash_id, chart_options[selected_title], position_index=next_pos, conn=db_conn)
                st.rerun()
    elif not available_charts:
        st.info("No saved charts available. Save charts from the chat view first.")

    # --- Render charts in grid ---
    if not dash_charts:
        st.info("This dashboard has no charts yet. Add charts using the control above.")
    else:
        # 2-column grid
        for i in range(0, len(dash_charts), 2):
            cols = st.columns(2)
            for j, col in enumerate(cols):
                idx = i + j
                if idx >= len(dash_charts):
                    break
                chart = dash_charts[idx]
                with col:
                    st.subheader(chart["title"])
                    spec = clean_vega_spec(chart["vega_spec"])
                    try:
                        st.vega_lite_chart(spec, width="stretch")
                    except Exception as e:
                        st.error(f"Failed to render: {e}")

                    if chart.get("executed_sql"):
                        with st.expander("SQL"):
                            st.code(chart["executed_sql"], language="sql")

                    btn_col1, btn_col2 = st.columns(2)
                    with btn_col1:
                        if st.button("Remove", key=f"rm-dash-chart-{chart['id']}", type="secondary"):
                            DashboardRepo.remove_chart(dash_id, chart["id"], conn=db_conn)
                            st.rerun()
                    with btn_col2:
                        if chart.get("executed_sql") and st.button("Send to Superset", key=f"ss-chart-{chart['id']}"):
                            with st.spinner("Publishing..."):
                                r = _publish_chart_to_superset(chart)
                            if r["success"]:
                                url_link = f" — [Open]({r['url']})" if r.get("url") else ""
                                st.success(f"Published! Chart ID: {r['chart_id']}{url_link}")
                            else:
                                st.error(f"Failed: {r['error']}")

    st.stop()


# ============================================================================
# CHAT VIEW MODE (default)
# ============================================================================

# ---------------------------------------------------------------------------
# Floating chat widget — CSS injection
# ---------------------------------------------------------------------------

if "chat_open" not in st.session_state:
    st.session_state.chat_open = True



# ---------------------------------------------------------------------------
# Chat toggle button in the header area
# ---------------------------------------------------------------------------

header_col1, header_col2 = st.columns([5, 1])
with header_col1:
    st.title("Dashboard Preview")
with header_col2:
    st.write("")  # vertical spacer to align with title
    chat_icon = ":material/close:" if st.session_state.chat_open else ":material/chat:"
    chat_label = "Chat" if not st.session_state.chat_open else "Hide"
    if st.button(chat_label, icon=chat_icon, key="chat_toggle"):
        st.session_state.chat_open = not st.session_state.chat_open
        st.rerun()


# ---------------------------------------------------------------------------
# Dashboard preview — full width
# ---------------------------------------------------------------------------

state = st.session_state.dashboard_state

# --- Intent badge + reasoning ---
if state.intent:
    intent_icons = {
        "data_qa": "💬", "visualization": "📊", "analytical": "🔬",
        "viz_refinement": "🎨", "conversational": "💭",
    }
    st.caption(f"{intent_icons.get(state.intent, '🤖')} Intent: **{state.intent}**")

    if state.reasoning_steps:
        with st.expander("Show reasoning", expanded=False):
            for step in state.reasoning_steps:
                st.markdown(f"- {step}")

# --- Text answer (data_qa and analytical intents) ---
if state.text_answer:
    st.markdown(state.text_answer)
    if state.current_chart_spec:
        st.divider()

# --- Chart area ---
has_chart = state.current_chart_spec and isinstance(state.current_chart_spec, dict)

if has_chart:
    # --- View toggle & row badge ---
    ctrl_col1, ctrl_col2, ctrl_spacer = st.columns([1, 2, 3])
    with ctrl_col1:
        view_mode = st.segmented_control(
            "View",
            options=["Chart", "Data Table"],
            default="Chart",
            key="viz_view_toggle",
        )
    with ctrl_col2:
        if view_mode != "Data Table":
            mark_override = st.segmented_control(
                "Chart type",
                options=["Auto (AI)", "Bar", "Line", "Scatter"],
                default="Auto (AI)",
                key="mark_override",
            )
        else:
            mark_override = None

    # Row count + column badge
    if state.current_data:
        _df_tmp = pd.DataFrame(state.current_data)
        st.caption(f"📊 {len(_df_tmp):,} rows × {len(_df_tmp.columns)} columns")

    if view_mode == "Data Table":
        if state.current_data:
            st.dataframe(pd.DataFrame(state.current_data), width="stretch")
        else:
            st.info("No data available.")
    else:
        try:
            chart_spec = clean_vega_spec(state.current_chart_spec)
            if state.current_data:
                chart_spec["data"] = {"values": state.current_data}

            if mark_override and mark_override != "Auto (AI)":
                chart_spec = copy.deepcopy(chart_spec)
                mark_map = {"Bar": "bar", "Line": "line", "Scatter": "point"}
                chart_spec["mark"] = mark_map[mark_override]

            st.vega_lite_chart(chart_spec, width="stretch")
        except Exception as e:
            st.error(f"Failed to render chart: {e}")
            with st.expander("Debug: Raw chart spec"):
                st.json(state.current_chart_spec)

elif not state.text_answer and not state.follow_up_question:
    # Empty state — show golden questions
    st.info("Ask a question or create a visualization. Try one of these:")
    gq_cols = st.columns(3)
    golden_qs = [
        "What was total revenue last year?",
        "Create a MoM sales timeline",
        "How does MoM growth in web traffic compare to MoM growth in revenue?",
        "What is the revenue-per-event by channel, and is it improving?",
        "What % of total MoM revenue change was contributed by each traffic source?",
        "Show order status distribution",
    ]
    for i, q in enumerate(golden_qs):
        with gq_cols[i % 3]:
            if st.button(f"💡 {q}", key=f"gq-{q[:20]}", width="stretch"):
                st.session_state["_prefill_prompt"] = q
                st.session_state.chat_open = True
                st.rerun()

if state.current_sql:
    with st.expander("How was this calculated?", expanded=False):
        st.code(state.current_sql, language="sql")
        if state.intent:
            st.caption(f"Pipeline: intent classification → {state.intent} → SQL generation → execution → {'chart' if state.current_chart_spec else 'text answer'}")

# --- Follow-up suggestions ---
if state.suggested_followups:
    st.markdown("**Suggested follow-ups:**")
    fu_cols = st.columns(min(len(state.suggested_followups), 3))
    for i, q in enumerate(state.suggested_followups[:3]):
        with fu_cols[i]:
            if st.button(f"💡 {q}", key=f"followup-{i}", width="stretch"):
                st.session_state["_prefill_prompt"] = q
                st.session_state.chat_open = True
                st.rerun()

# Actions row
if state.current_chart_spec and state.current_data:
    st.divider()
    col_save, col_export = st.columns([2, 1])

    with col_save:
        chart_title = st.text_input("Chart title", value=state.current_query or "Untitled Chart", key="save_title")

        # Dashboard picker — select existing or create new
        dashboards = DashboardRepo.list_by_workspace(current_workspace["id"], conn=db_conn)
        dash_names = [d["title"] for d in dashboards] + ["+ Create New Dashboard"]
        selected_dash_name = st.selectbox("Save to dashboard", dash_names, key="save-to-dash")

        new_dash_name = None
        if selected_dash_name == "+ Create New Dashboard":
            new_dash_name = st.text_input("New dashboard name", value="My Dashboard", key="new-dash-name-inline")

        if st.button("Save Chart to Dashboard", type="primary"):
            # 1. Save the chart with embedded data
            save_spec = clean_vega_spec(state.current_chart_spec)
            if state.current_data:
                save_spec["data"] = {"values": state.current_data}
            chart = SavedChartRepo.create(
                workspace_id=current_workspace["id"],
                title=chart_title,
                vega_spec=save_spec,
                executed_sql=state.current_sql,
                created_by=current_user["id"],
                session_id=session_id,
                conn=db_conn,
            )

            # 2. Resolve target dashboard
            if selected_dash_name == "+ Create New Dashboard":
                dash_title = (new_dash_name or "").strip() or "My Dashboard"
                target_dash = DashboardRepo.create(
                    workspace_id=current_workspace["id"],
                    title=dash_title,
                    created_by=current_user["id"],
                    conn=db_conn,
                )
            else:
                target_dash = next(d for d in dashboards if d["title"] == selected_dash_name)

            # 3. Add chart to dashboard
            existing = DashboardRepo.get_charts(target_dash["id"], conn=db_conn)
            DashboardRepo.add_chart(
                target_dash["id"],
                chart["id"],
                position_index=len(existing),
                conn=db_conn,
            )
            st.success(f"Chart '{chart_title}' saved to dashboard '{target_dash['title']}'!")
            st.rerun()

    with col_export:
        try:
            report_html = build_report(state)
            st.download_button(
                label="Export Report as HTML",
                data=report_html,
                file_name="gendash_report.html",
                mime="text/html",
            )
        except Exception as e:
            logger.warning("Report export failed: %s", e)
        if state.current_data:
            csv_data = pd.DataFrame(state.current_data).to_csv(index=False)
            st.download_button(
                label="Download CSV",
                data=csv_data,
                file_name="gendash_data.csv",
                mime="text/csv",
                key="csv_download",
            )


# ---------------------------------------------------------------------------
# Floating chat panel (bottom-right drawer)
# ---------------------------------------------------------------------------

if st.session_state.chat_open:
    st.divider()
    st.subheader("💬 Chat")

    # Render message history using native Streamlit chat components
    db_messages = load_messages(session_id)
    chat_container = st.container(height=400)
    with chat_container:
        if not db_messages:
            st.caption("Ask a question to get started.")
        for msg in db_messages:
            role = msg["role"]
            with st.chat_message(role):
                st.markdown(msg["content"])
                # Inline feedback for assistant messages
                if role == "assistant":
                    cur_fb = msg.get("feedback")
                    fc1, fc2, fc_spacer = st.columns([1, 1, 6])
                    with fc1:
                        up_type = "primary" if cur_fb == "up" else "secondary"
                        if st.button("👍", key=f"fb-up-{msg['id']}", type=up_type):
                            new_fb = None if cur_fb == "up" else "up"
                            MessageRepo.set_feedback(msg["id"], new_fb, conn=db_conn)
                            st.rerun()
                    with fc2:
                        down_type = "primary" if cur_fb == "down" else "secondary"
                        if st.button("👎", key=f"fb-down-{msg['id']}", type=down_type):
                            new_fb = None if cur_fb == "down" else "down"
                            MessageRepo.set_feedback(msg["id"], new_fb, conn=db_conn)
                            st.rerun()

    # Delete last message pair button
    if db_messages:
        if st.button("🗑️ Delete last message", key="delete_last_msg", type="secondary"):
            deleted = MessageRepo.delete_last_pair(session_id, conn=db_conn)
            if deleted:
                if st.session_state.agent_message_history:
                    st.session_state.agent_message_history = st.session_state.agent_message_history[:-deleted]
                st.rerun()

    # Chat input
    _prefill = st.session_state.pop("_prefill_prompt", None)
    if _prefill:
        prompt = _prefill
    elif prompt := st.chat_input("Ask about your data...", key="chat_input_main"):
        pass
    else:
        prompt = None
    if prompt:
        # Save & display user message
        MessageRepo.create(session_id, "user", prompt, conn=db_conn)

        # Auto-title session from first prompt
        session = SessionRepo.get(session_id, conn=db_conn)
        if session and (session["title"] is None or session["title"] == "New Chat"):
            title = prompt[:60] + ("..." if len(prompt) > 60 else "")
            SessionRepo.update_title(session_id, title, conn=db_conn)

        # Call Dashboard Agent
        status_container = st.status("Analyzing your request...", expanded=True)
        try:
            superset_client = SupersetClient(
                base_url=settings.superset_mcp_url,
                superset_username=settings.superset_username,
                superset_password=settings.superset_password,
            )
            deps = DashboardDeps(bq_client=bq_client, superset_client=superset_client)
            def _safe_status_update(msg):
                try:
                    status_container.write(msg)
                except Exception:
                    pass
            deps.on_status = _safe_status_update

            # Restore prior data context so viz refinements can reuse it
            prior = st.session_state.last_deps_context
            if prior:
                deps.last_sql = prior.get("last_sql")
                deps.last_profile = prior.get("last_profile")
                if prior.get("last_data"):
                    deps.dataframes["current"] = DataFrameWrapper(
                        df=pd.DataFrame(prior["last_data"]), name="current"
                    )

            # Reuse a persistent event loop to avoid "Event loop is closed"
            # errors from libraries that cache loop references internally.
            if "event_loop" not in st.session_state or st.session_state.event_loop.is_closed():
                st.session_state.event_loop = asyncio.new_event_loop()
            loop = st.session_state.event_loop
            asyncio.set_event_loop(loop)
            result = loop.run_until_complete(run_with_intent_routing(
                prompt,
                deps=deps,
                message_history=st.session_state.agent_message_history or None,
            ))
            st.session_state.agent_message_history = result.all_messages()
            state: DashboardState = result.output

            # Inject actual data from the stored DataFrame (not sent to LLM to save tokens)
            df_wrapper = deps.dataframes.get("current")
            if df_wrapper is not None and (not state.current_data):
                state.current_data = df_wrapper.df.to_dict(orient="records")

            logger.debug("intent=%s chart_spec=%s text_answer=%s", state.intent, type(state.current_chart_spec), bool(state.text_answer))
            logger.debug("data rows=%d", len(state.current_data) if state.current_data else 0)

            # Preserve prior chart/data when the agent only returned a follow-up question
            prev = st.session_state.dashboard_state
            if state.follow_up_question and not state.current_chart_spec:
                state.current_chart_spec = prev.current_chart_spec
                state.current_chart_library = prev.current_chart_library
                state.current_data = prev.current_data
                state.current_sql = state.current_sql or prev.current_sql

            # For data_qa, preserve prior chart if user is just asking questions
            if state.intent == "data_qa" and not state.current_chart_spec:
                state.current_chart_spec = prev.current_chart_spec
                state.current_chart_library = prev.current_chart_library
                if not state.current_data:
                    state.current_data = prev.current_data

            st.session_state.dashboard_state = state

            # Persist deps context for next turn's viz refinements
            st.session_state.last_deps_context = {
                "last_sql": deps.last_sql,
                "last_profile": deps.last_profile,
                "last_data": state.current_data,
            }

            # Build response text based on intent
            if state.follow_up_question:
                response_text = state.follow_up_question
            elif state.text_answer:
                response_text = state.text_answer
            else:
                response_text = f"Processed request: {prompt}"

            intent_label = state.intent or "unknown"
            status_container.update(
                label=f"Done — {intent_label}",
                state="complete",
                expanded=False,
            )
            MessageRepo.create(
                session_id, "assistant", response_text,
                generated_sql=state.current_sql,
                conn=db_conn,
            )
            st.rerun()

        except Exception as e:
            status_container.update(label="Error", state="error", expanded=False)
            error_text = f"Error: {e}"
            st.error(error_text)
            MessageRepo.create(session_id, "assistant", error_text, conn=db_conn)
else:
    # Chat closed — still need input for golden question prefill
    _prefill = st.session_state.pop("_prefill_prompt", None)
    if _prefill:
        st.session_state["_prefill_prompt"] = _prefill
        st.session_state.chat_open = True
        st.rerun()
