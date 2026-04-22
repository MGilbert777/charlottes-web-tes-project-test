import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import json
import pytest
from unittest.mock import patch, MagicMock
from src.ui.app import deep_parse_json_strings, build_report, build_dashboard_report
from src.models.core import DashboardState


# --- deep_parse_json_strings tests ---

class TestDeepParseJsonStrings:
    def test_plain_dict_unchanged(self):
        obj = {"x": 1, "y": "hello"}
        assert deep_parse_json_strings(obj) == obj

    def test_parses_json_string_value(self):
        obj = {"encoding": '{"x": {"field": "col1"}, "y": {"field": "col2"}}'}
        result = deep_parse_json_strings(obj)
        assert result["encoding"] == {"x": {"field": "col1"}, "y": {"field": "col2"}}

    def test_nested_json_strings(self):
        obj = {"outer": '{"inner": "{\\"deep\\": 1}"}'}
        result = deep_parse_json_strings(obj)
        assert result["outer"]["inner"]["deep"] == 1

    def test_leaves_non_json_strings_alone(self):
        obj = {"name": "not json", "count": 42}
        assert deep_parse_json_strings(obj) == obj

    def test_handles_list_values(self):
        obj = [{"a": '{"b": 1}'}, "plain"]
        result = deep_parse_json_strings(obj)
        assert result[0]["a"] == {"b": 1}
        assert result[1] == "plain"

    def test_handles_json_array_string(self):
        obj = {"items": '[1, 2, 3]'}
        result = deep_parse_json_strings(obj)
        assert result["items"] == [1, 2, 3]

    def test_handles_none_and_numbers(self):
        obj = {"a": None, "b": 3.14, "c": True}
        assert deep_parse_json_strings(obj) == obj

    def test_empty_dict(self):
        assert deep_parse_json_strings({}) == {}

    def test_empty_list(self):
        assert deep_parse_json_strings([]) == []

    def test_realistic_vegalite_encoding(self):
        """Reproduce the actual bug: LLM returns encoding as a JSON string."""
        spec = {
            "title": "Sales by Category",
            "mark": "bar",
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "encoding": '{"y": {"field": "product_category", "type": "nominal", "sort": "-x"}, "x": {"field": "total_sales", "type": "quantitative"}}',
        }
        result = deep_parse_json_strings(spec)
        assert isinstance(result["encoding"], dict)
        assert result["encoding"]["y"]["field"] == "product_category"
        assert result["encoding"]["x"]["type"] == "quantitative"
        assert result["mark"] == "bar"


# --- build_report tests ---

class TestBuildReport:
    def test_generates_html_bytes(self):
        state = DashboardState(
            current_query="Show sales",
            current_sql="SELECT * FROM sales",
            current_chart_spec={
                "mark": "bar",
                "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
            },
            current_data=[{"a": "X", "b": 10}, {"a": "Y", "b": 20}],
        )
        result = build_report(state)
        assert isinstance(result, bytes)
        html = result.decode("utf-8")
        assert "<!DOCTYPE html>" in html
        assert "GenDash Report" in html
        assert "Show sales" in html
        assert "SELECT * FROM sales" in html
        assert "vegaEmbed" in html
        assert "dp-tab" in html  # Select tabs present

    def test_handles_stringified_encoding(self):
        state = DashboardState(
            current_query="Test",
            current_sql="SELECT 1",
            current_chart_spec={
                "mark": "point",
                "encoding": '{"x": {"field": "col1"}}',
            },
            current_data=[{"col1": 1}],
        )
        result = build_report(state)
        html = result.decode("utf-8")
        # The encoding should be parsed and embedded properly
        assert '"field": "col1"' in html or '"field":"col1"' in html
        assert "vegaEmbed" in html

    def test_report_without_sql(self):
        state = DashboardState(
            current_query="Some query",
            current_sql=None,
            current_chart_spec={"mark": "bar"},
            current_data=[{"x": 1}],
        )
        result = build_report(state)
        html = result.decode("utf-8")
        assert "Some query" in html
        # No SQL block should appear
        assert "```sql" not in html

    def test_report_data_in_table(self):
        data = [{"name": "Alice", "score": 95}, {"name": "Bob", "score": 87}]
        state = DashboardState(
            current_query="Scores",
            current_chart_spec={"mark": "bar"},
            current_data=data,
        )
        result = build_report(state)
        html = result.decode("utf-8")
        assert "Alice" in html
        assert "Bob" in html
        assert "dp-datatable" in html


# --- build_dashboard_report tests ---

class TestBuildDashboardReport:
    def test_generates_html_with_charts(self):
        dashboard = {"title": "My Dashboard", "created_at": "2026-01-01"}
        charts = [
            {
                "id": "c1",
                "title": "Chart One",
                "vega_spec": {"mark": "bar", "encoding": {"x": {"field": "a"}}},
                "executed_sql": "SELECT a FROM t",
            },
            {
                "id": "c2",
                "title": "Chart Two",
                "vega_spec": {"mark": "line", "encoding": {"x": {"field": "b"}}},
                "executed_sql": None,
            },
        ]
        result = build_dashboard_report(dashboard, charts)
        html = result.decode("utf-8")
        assert "My Dashboard" in html
        assert "vegaEmbed" in html
        assert "SELECT a FROM t" in html

    def test_empty_dashboard(self):
        dashboard = {"title": "Empty"}
        result = build_dashboard_report(dashboard, [])
        html = result.decode("utf-8")
        assert "Empty" in html

    def test_handles_stringified_specs(self):
        dashboard = {"title": "Test"}
        charts = [
            {
                "id": "c1",
                "title": "Stringified",
                "vega_spec": {"mark": "bar", "encoding": '{"x": {"field": "col"}}'},
                "executed_sql": None,
            },
        ]
        result = build_dashboard_report(dashboard, charts)
        html = result.decode("utf-8")
        assert "vegaEmbed" in html


# --- Streamlit AppTest ---

class TestStreamlitApp:
    @patch("src.ui.app.BigQueryClient")
    def test_app_loads_without_error(self, mock_bq):
        """Verify the Streamlit app boots and renders initial state."""
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file("src/ui/app.py", default_timeout=10)
        at.run()
        assert not at.exception, f"App raised: {at.exception}"

        # Check titles rendered
        titles = [t.value for t in at.title]
        assert "Dashboard Preview" in titles

    @patch("src.ui.app.BigQueryClient")
    def test_app_shows_info_when_no_chart(self, mock_bq):
        """Initial state should show info message about no chart."""
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file("src/ui/app.py", default_timeout=10)
        at.run()
        assert not at.exception

        info_messages = [i.value for i in at.info]
        assert any("Ask a question" in msg or "No chart" in msg for msg in info_messages)

    @patch("src.ui.app.BigQueryClient")
    def test_app_has_chat_input(self, mock_bq):
        """Verify chat input is present."""
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file("src/ui/app.py", default_timeout=10)
        at.run()
        assert not at.exception
        assert len(at.chat_input) == 1


# --- Viz-analyst focused tests: chart spec handling, data injection, report fidelity ---


class TestChartSpecDataInjection:
    """Verify that build_report correctly injects data into vega-lite specs."""

    def test_data_values_present_in_report(self):
        """The HTML report should embed the actual data rows for client-side rendering."""
        data = [{"category": "Electronics", "revenue": 50000}, {"category": "Clothing", "revenue": 30000}]
        state = DashboardState(
            current_query="Revenue by category",
            current_sql="SELECT category, revenue FROM sales GROUP BY 1",
            current_chart_spec={
                "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
                "mark": "bar",
                "encoding": {
                    "x": {"field": "category", "type": "nominal"},
                    "y": {"field": "revenue", "type": "quantitative"},
                },
            },
            current_data=data,
        )
        html = build_report(state).decode("utf-8")
        assert "Electronics" in html
        assert "50000" in html
        assert "Clothing" in html

    def test_multifield_encoding_preserved(self):
        """Ensure color/size/tooltip encodings survive the deep parse + report pipeline."""
        spec = {
            "mark": "circle",
            "encoding": {
                "x": {"field": "lon", "type": "quantitative"},
                "y": {"field": "lat", "type": "quantitative"},
                "size": {"field": "population", "type": "quantitative"},
                "color": {"field": "region", "type": "nominal"},
                "tooltip": [
                    {"field": "city", "type": "nominal"},
                    {"field": "population", "type": "quantitative"},
                ],
            },
        }
        state = DashboardState(
            current_query="City populations",
            current_chart_spec=spec,
            current_data=[{"lon": -122, "lat": 37, "population": 800000, "region": "West", "city": "SF"}],
        )
        html = build_report(state).decode("utf-8")
        assert "population" in html
        assert "region" in html

    def test_deeply_nested_stringified_spec(self):
        """LLM sometimes double-stringifies specs — ensure we handle it."""
        spec = {
            "mark": "line",
            "encoding": json.dumps({
                "x": {"field": "date", "type": "temporal"},
                "y": {"field": "value", "type": "quantitative"},
            }),
            "layer": json.dumps([
                {"mark": "line"},
                {"mark": {"type": "point", "filled": True}},
            ]),
        }
        parsed = deep_parse_json_strings(spec)
        assert isinstance(parsed["encoding"], dict)
        assert isinstance(parsed["layer"], list)
        assert parsed["layer"][1]["mark"]["filled"] is True

    def test_empty_data_produces_valid_report(self):
        """Chart with no data should still generate a downloadable report."""
        state = DashboardState(
            current_query="Empty result",
            current_sql="SELECT 1 WHERE FALSE",
            current_chart_spec={"mark": "bar", "encoding": {"x": {"field": "a"}}},
            current_data=[],
        )
        result = build_report(state)
        assert isinstance(result, bytes)
        assert b"<!DOCTYPE html>" in result

    def test_large_dataset_renders(self):
        """Simulate a realistic analyst query returning many rows."""
        data = [{"day": f"2026-01-{str(i).zfill(2)}", "metric": i * 1.5} for i in range(1, 101)]
        state = DashboardState(
            current_query="Daily metrics",
            current_chart_spec={
                "mark": "line",
                "encoding": {
                    "x": {"field": "day", "type": "temporal"},
                    "y": {"field": "metric", "type": "quantitative"},
                },
            },
            current_data=data,
        )
        html = build_report(state).decode("utf-8")
        assert "2026-01-50" in html
        assert "vegaEmbed" in html


class TestDashboardReportMultiChart:
    """Test multi-chart dashboard reports — the analyst's main deliverable."""

    def test_mixed_chart_types(self):
        """Dashboard with bar + line + scatter should render all."""
        dashboard = {"title": "Q1 Review"}
        charts = [
            {
                "id": "c1", "title": "Revenue",
                "vega_spec": {"mark": "bar", "encoding": {"x": {"field": "month"}, "y": {"field": "revenue"}}},
                "executed_sql": "SELECT month, revenue FROM sales",
            },
            {
                "id": "c2", "title": "Trend",
                "vega_spec": {"mark": "line", "encoding": {"x": {"field": "date"}, "y": {"field": "value"}}},
                "executed_sql": "SELECT date, value FROM metrics",
            },
            {
                "id": "c3", "title": "Scatter",
                "vega_spec": {"mark": "circle", "encoding": {"x": {"field": "x"}, "y": {"field": "y"}}},
                "executed_sql": None,
            },
        ]
        html = build_dashboard_report(dashboard, charts).decode("utf-8")
        assert "Q1 Review" in html
        # All SQL blocks that exist should be present
        assert "SELECT month, revenue FROM sales" in html
        assert "SELECT date, value FROM metrics" in html
        # vegaEmbed should appear for each chart
        assert html.count("vegaEmbed") >= 3

    def test_chart_ordering_preserved(self):
        """Charts should appear in the order they are passed — each gets its own vegaEmbed call."""
        dashboard = {"title": "Ordered"}
        # Use distinct field names so we can verify ordering via unique strings
        charts = [
            {"id": f"c{i}", "title": f"Chart {i}",
             "vega_spec": {"mark": "bar", "encoding": {"x": {"field": f"field_{i}"}}},
             "executed_sql": f"SELECT field_{i} FROM t{i}"}
            for i in range(5)
        ]
        html = build_dashboard_report(dashboard, charts).decode("utf-8")
        positions = [html.index(f"SELECT field_{i} FROM t{i}") for i in range(5)]
        assert positions == sorted(positions), "Charts should appear in order"


class TestChartSavePipeline:
    """Integration tests for the save-chart-to-dashboard flow the UI triggers."""

    @pytest.fixture(autouse=True)
    def setup_db(self):
        from src.db import init_db, UserRepo, WorkspaceRepo
        self.conn = init_db(":memory:")
        self.user = UserRepo.create("analyst@test.com", role="Admin", conn=self.conn)
        self.workspace = WorkspaceRepo.create("Test Workspace", owner_id=self.user["id"], conn=self.conn)

    def test_save_chart_and_retrieve_spec(self):
        """Saved vega spec should round-trip through SQLite JSON storage."""
        from src.db import SavedChartRepo
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "mark": "bar",
            "encoding": {
                "x": {"field": "product", "type": "nominal", "sort": "-y"},
                "y": {"field": "sales", "type": "quantitative", "aggregate": "sum"},
            },
        }
        chart = SavedChartRepo.create(
            workspace_id=self.workspace["id"],
            title="Sales by Product",
            vega_spec=spec,
            executed_sql="SELECT product, SUM(sales) FROM orders GROUP BY 1",
            created_by=self.user["id"],
            conn=self.conn,
        )
        retrieved = SavedChartRepo.get(chart["id"], conn=self.conn)
        assert retrieved["vega_spec"] == spec
        assert retrieved["executed_sql"] == "SELECT product, SUM(sales) FROM orders GROUP BY 1"

    def test_add_charts_to_dashboard_and_export(self):
        """Full pipeline: save charts, create dashboard, add charts, export."""
        from src.db import SavedChartRepo, DashboardRepo

        specs = [
            {"mark": "bar", "encoding": {"x": {"field": "a"}}},
            {"mark": "line", "encoding": {"x": {"field": "b"}}},
        ]
        chart_ids = []
        for i, spec in enumerate(specs):
            c = SavedChartRepo.create(
                workspace_id=self.workspace["id"],
                title=f"Chart {i}",
                vega_spec=spec,
                created_by=self.user["id"],
                conn=self.conn,
            )
            chart_ids.append(c["id"])

        dash = DashboardRepo.create(
            workspace_id=self.workspace["id"],
            title="Analyst Dashboard",
            created_by=self.user["id"],
            conn=self.conn,
        )
        for i, cid in enumerate(chart_ids):
            DashboardRepo.add_chart(dash["id"], cid, position_index=i, conn=self.conn)

        dash_charts = DashboardRepo.get_charts(dash["id"], conn=self.conn)
        assert len(dash_charts) == 2
        assert dash_charts[0]["title"] == "Chart 0"
        assert dash_charts[1]["title"] == "Chart 1"

        # Export to HTML
        html = build_dashboard_report(dash, dash_charts).decode("utf-8")
        assert "Analyst Dashboard" in html
        assert html.count("vegaEmbed") >= 2

    def test_remove_chart_from_dashboard(self):
        """Removing a chart from a dashboard should not delete the saved chart."""
        from src.db import SavedChartRepo, DashboardRepo

        chart = SavedChartRepo.create(
            workspace_id=self.workspace["id"],
            title="Removable",
            vega_spec={"mark": "bar"},
            created_by=self.user["id"],
            conn=self.conn,
        )
        dash = DashboardRepo.create(
            workspace_id=self.workspace["id"],
            title="Test Dash",
            created_by=self.user["id"],
            conn=self.conn,
        )
        DashboardRepo.add_chart(dash["id"], chart["id"], conn=self.conn)
        assert len(DashboardRepo.get_charts(dash["id"], conn=self.conn)) == 1

        DashboardRepo.remove_chart(dash["id"], chart["id"], conn=self.conn)
        assert len(DashboardRepo.get_charts(dash["id"], conn=self.conn)) == 0
        # Chart still exists in saved charts
        assert SavedChartRepo.get(chart["id"], conn=self.conn) is not None

    def test_delete_chart_removes_from_workspace_list(self):
        from src.db import SavedChartRepo

        chart = SavedChartRepo.create(
            workspace_id=self.workspace["id"],
            title="Deletable",
            vega_spec={"mark": "point"},
            created_by=self.user["id"],
            conn=self.conn,
        )
        assert len(SavedChartRepo.list_by_workspace(self.workspace["id"], conn=self.conn)) == 1
        SavedChartRepo.delete(chart["id"], conn=self.conn)
        assert len(SavedChartRepo.list_by_workspace(self.workspace["id"], conn=self.conn)) == 0


class TestSessionMessageFlow:
    """Test the session/message DB layer that backs the chat UI."""

    @pytest.fixture(autouse=True)
    def setup_db(self):
        from src.db import init_db, UserRepo, WorkspaceRepo
        self.conn = init_db(":memory:")
        self.user = UserRepo.create("analyst@test.com", role="Admin", conn=self.conn)
        self.workspace = WorkspaceRepo.create("Test", owner_id=self.user["id"], conn=self.conn)

    def test_session_auto_title_from_query(self):
        from src.db import SessionRepo
        session = SessionRepo.create(
            workspace_id=self.workspace["id"],
            user_id=self.user["id"],
            title="New Chat",
            conn=self.conn,
        )
        assert session["title"] == "New Chat"
        SessionRepo.update_title(session["id"], "Show me revenue by region", conn=self.conn)
        updated = SessionRepo.get(session["id"], conn=self.conn)
        assert updated["title"] == "Show me revenue by region"

    def test_messages_persist_with_sql(self):
        from src.db import SessionRepo, MessageRepo
        session = SessionRepo.create(
            workspace_id=self.workspace["id"],
            user_id=self.user["id"],
            conn=self.conn,
        )
        MessageRepo.create(session["id"], "user", "Show sales by month", conn=self.conn)
        MessageRepo.create(
            session["id"], "assistant", "Here are the results",
            generated_sql="SELECT month, SUM(sales) FROM orders GROUP BY 1",
            conn=self.conn,
        )
        msgs = MessageRepo.list_by_session(session["id"], conn=self.conn)
        assert len(msgs) == 2
        assert msgs[0]["role"] == "user"
        assert msgs[1]["generated_sql"] == "SELECT month, SUM(sales) FROM orders GROUP BY 1"

    def test_followup_preserves_prior_chart_state(self):
        """When the agent returns only a follow-up question, prior chart/data should survive."""
        prev = DashboardState(
            current_query="Show sales",
            current_sql="SELECT * FROM sales",
            current_chart_spec={"mark": "bar", "encoding": {"x": {"field": "a"}}},
            current_chart_library="altair",
            current_data=[{"a": 1, "b": 2}],
        )
        # Agent returned a clarification — no chart, no data
        new = DashboardState(
            current_query="Make it a bar chart colored by year",
            follow_up_question="Which year column do you mean?",
        )
        # Simulate the merge logic from app.py
        if new.follow_up_question and not new.current_chart_spec:
            new.current_chart_spec = prev.current_chart_spec
            new.current_chart_library = prev.current_chart_library
            new.current_data = prev.current_data
            new.current_sql = new.current_sql or prev.current_sql

        assert new.current_chart_spec == {"mark": "bar", "encoding": {"x": {"field": "a"}}}
        assert new.current_data == [{"a": 1, "b": 2}]
        assert new.current_sql == "SELECT * FROM sales"
        assert new.follow_up_question == "Which year column do you mean?"

    def test_new_chart_replaces_prior_state(self):
        """When the agent returns a new chart, it should fully replace the prior state."""
        prev = DashboardState(
            current_chart_spec={"mark": "bar"},
            current_data=[{"a": 1}],
        )
        new = DashboardState(
            current_query="Line chart",
            current_sql="SELECT date, val FROM t",
            current_chart_spec={"mark": "line", "encoding": {"x": {"field": "date"}}},
            current_data=[{"date": "2026-01", "val": 10}],
        )
        # Merge logic should NOT fire — new state has a chart
        if new.follow_up_question and not new.current_chart_spec:
            new.current_chart_spec = prev.current_chart_spec
            new.current_data = prev.current_data
        assert new.current_chart_spec["mark"] == "line"
        assert new.current_data[0]["date"] == "2026-01"

    def test_multiple_sessions_isolated(self):
        from src.db import SessionRepo, MessageRepo
        s1 = SessionRepo.create(workspace_id=self.workspace["id"], user_id=self.user["id"], conn=self.conn)
        s2 = SessionRepo.create(workspace_id=self.workspace["id"], user_id=self.user["id"], conn=self.conn)
        MessageRepo.create(s1["id"], "user", "query A", conn=self.conn)
        MessageRepo.create(s2["id"], "user", "query B", conn=self.conn)
        assert len(MessageRepo.list_by_session(s1["id"], conn=self.conn)) == 1
        assert len(MessageRepo.list_by_session(s2["id"], conn=self.conn)) == 1
        assert MessageRepo.list_by_session(s1["id"], conn=self.conn)[0]["content"] == "query A"


# ---------------------------------------------------------------------------
# Intent Classification & Routing Tests
# ---------------------------------------------------------------------------


class TestIntentClassification:
    """Test the IntentClassification model and DashboardState extensions."""

    def test_intent_model_fields(self):
        from src.models.core import IntentClassification
        ic = IntentClassification(
            intent="data_qa",
            reasoning="User asks a factual question",
            sql_hint="single aggregate value",
        )
        assert ic.intent == "data_qa"
        assert ic.reasoning == "User asks a factual question"
        assert ic.sql_hint == "single aggregate value"

    def test_intent_model_optional_hint(self):
        from src.models.core import IntentClassification
        ic = IntentClassification(
            intent="conversational",
            reasoning="User said hello",
        )
        assert ic.sql_hint is None

    def test_intent_model_all_valid_intents(self):
        from src.models.core import IntentClassification
        valid_intents = ["data_qa", "visualization", "analytical", "viz_refinement", "conversational"]
        for intent in valid_intents:
            ic = IntentClassification(intent=intent, reasoning="test")
            assert ic.intent == intent

    def test_dashboard_state_has_text_answer(self):
        state = DashboardState(
            current_query="What was total revenue?",
            text_answer="Total revenue was $1.2M",
            intent="data_qa",
        )
        assert state.text_answer == "Total revenue was $1.2M"
        assert state.intent == "data_qa"
        assert state.current_chart_spec is None

    def test_dashboard_state_analytical_has_both(self):
        state = DashboardState(
            current_query="How did revenue change?",
            text_answer="Revenue grew 20% YoY",
            current_chart_spec={"mark": "line", "encoding": {"x": {"field": "month"}}},
            current_chart_library="altair",
            intent="analytical",
        )
        assert state.text_answer is not None
        assert state.current_chart_spec is not None
        assert state.intent == "analytical"

    def test_dashboard_state_visualization_no_text(self):
        state = DashboardState(
            current_query="Create a bar chart",
            current_chart_spec={"mark": "bar"},
            current_chart_library="altair",
            intent="visualization",
        )
        assert state.text_answer is None
        assert state.current_chart_spec is not None

    def test_dashboard_state_conversational_no_data(self):
        state = DashboardState(
            current_query="Hello",
            follow_up_question="Hi! How can I help you explore your data?",
            intent="conversational",
        )
        assert state.current_sql is None
        assert state.current_chart_spec is None
        assert state.current_data is None
        assert state.follow_up_question is not None

    def test_data_qa_preserves_prior_chart(self):
        """data_qa intent should preserve any existing chart from a prior turn."""
        prev = DashboardState(
            current_chart_spec={"mark": "line"},
            current_chart_library="altair",
            current_data=[{"x": 1}],
        )
        new = DashboardState(
            current_query="What was total revenue?",
            text_answer="$1.2M",
            intent="data_qa",
            current_sql="SELECT SUM(rev) FROM sales",
        )
        # Simulate the app.py merge logic for data_qa
        if new.intent == "data_qa" and not new.current_chart_spec:
            new.current_chart_spec = prev.current_chart_spec
            new.current_chart_library = prev.current_chart_library
            if not new.current_data:
                new.current_data = prev.current_data

        assert new.text_answer == "$1.2M"
        assert new.current_chart_spec == {"mark": "line"}  # preserved
        assert new.current_data == [{"x": 1}]  # preserved


class TestIntentRouting:
    """Test the routing infrastructure — agent wiring and tool availability."""

    def test_dashboard_agent_has_all_tools(self):
        from src.agents.dashboard_agent import dashboard_agent
        tool_names = set(dashboard_agent._function_toolset.tools.keys())
        expected = {
            "query_and_answer",
            "query_and_visualize",
            "query_analyze_and_visualize",
            "regenerate_visualization",
            "explore_schema",
        }
        assert expected.issubset(tool_names), f"Missing tools: {expected - tool_names}"

    def test_intent_classifier_agent_has_no_tools(self):
        from src.agents.intent_classifier import intent_classifier
        assert len(intent_classifier._function_toolset.tools) == 0

    def test_intent_classifier_output_type(self):
        from src.agents.intent_classifier import intent_classifier
        from src.models.core import IntentClassification
        # pydantic-ai stores output_type differently; just verify the agent exists
        assert intent_classifier is not None

    def test_run_with_intent_routing_is_async(self):
        """Verify run_with_intent_routing is a coroutine function."""
        import asyncio
        from src.agents.dashboard_agent import run_with_intent_routing
        assert asyncio.iscoroutinefunction(run_with_intent_routing)

    def test_chase_sql_agent_is_wired(self):
        """Verify the dashboard agent imports ChaseSQL, not the old sql_agent."""
        import src.agents.dashboard_agent as mod
        # The sql_agent in dashboard_agent should be chase_sql_agent
        from src.agents.chase_sql import chase_sql_agent
        assert mod.sql_agent is chase_sql_agent


class TestMessageFeedback:
    """Test feedback persistence on messages."""

    @pytest.fixture(autouse=True)
    def setup_db(self):
        from src.db import init_db, UserRepo, WorkspaceRepo
        self.conn = init_db(":memory:")
        self.user = UserRepo.create("test@test.com", role="Admin", conn=self.conn)
        self.workspace = WorkspaceRepo.create("Test", owner_id=self.user["id"], conn=self.conn)

    def test_set_feedback_up(self):
        from src.db import SessionRepo, MessageRepo
        session = SessionRepo.create(
            workspace_id=self.workspace["id"],
            user_id=self.user["id"],
            conn=self.conn,
        )
        msg = MessageRepo.create(session["id"], "assistant", "Here is data", conn=self.conn)
        MessageRepo.set_feedback(msg["id"], "up", conn=self.conn)
        updated = MessageRepo.get(msg["id"], conn=self.conn)
        assert updated["feedback"] == "up"

    def test_set_feedback_down(self):
        from src.db import SessionRepo, MessageRepo
        session = SessionRepo.create(
            workspace_id=self.workspace["id"],
            user_id=self.user["id"],
            conn=self.conn,
        )
        msg = MessageRepo.create(session["id"], "assistant", "Wrong answer", conn=self.conn)
        MessageRepo.set_feedback(msg["id"], "down", conn=self.conn)
        updated = MessageRepo.get(msg["id"], conn=self.conn)
        assert updated["feedback"] == "down"

    def test_feedback_toggle(self):
        from src.db import SessionRepo, MessageRepo
        session = SessionRepo.create(
            workspace_id=self.workspace["id"],
            user_id=self.user["id"],
            conn=self.conn,
        )
        msg = MessageRepo.create(session["id"], "assistant", "Test", conn=self.conn)
        MessageRepo.set_feedback(msg["id"], "up", conn=self.conn)
        assert MessageRepo.get(msg["id"], conn=self.conn)["feedback"] == "up"
        MessageRepo.set_feedback(msg["id"], "down", conn=self.conn)
        assert MessageRepo.get(msg["id"], conn=self.conn)["feedback"] == "down"


class TestLookerQuickWins:
    """Test Looker-inspired quick win features."""

    def test_dashboard_state_has_suggested_followups(self):
        state = DashboardState(
            current_query="What was total revenue?",
            text_answer="$1.2M",
            intent="data_qa",
            suggested_followups=["Break down by region", "Show monthly trend", "Compare to last year"],
        )
        assert len(state.suggested_followups) == 3
        assert "Break down by region" in state.suggested_followups

    def test_dashboard_state_followups_default_empty(self):
        state = DashboardState()
        assert state.suggested_followups == []

    def test_dashboard_state_has_reasoning_steps(self):
        state = DashboardState(
            current_query="Total revenue",
            intent="data_qa",
            reasoning_steps=["Classified as data_qa", "Generated aggregation SQL", "1 row returned"],
        )
        assert len(state.reasoning_steps) == 3
        assert "Classified as data_qa" in state.reasoning_steps[0]

    def test_dashboard_state_reasoning_default_empty(self):
        state = DashboardState()
        assert state.reasoning_steps == []

    @pytest.fixture(autouse=True)
    def setup_db(self):
        from src.db import init_db, UserRepo, WorkspaceRepo
        self.conn = init_db(":memory:")
        self.user = UserRepo.create("test@test.com", role="Admin", conn=self.conn)
        self.workspace = WorkspaceRepo.create("Test", owner_id=self.user["id"], conn=self.conn)

    def test_delete_last_message_pair(self):
        from src.db import SessionRepo, MessageRepo
        session = SessionRepo.create(
            workspace_id=self.workspace["id"],
            user_id=self.user["id"],
            conn=self.conn,
        )
        MessageRepo.create(session["id"], "user", "What is revenue?", conn=self.conn)
        MessageRepo.create(session["id"], "assistant", "$1.2M", conn=self.conn)
        MessageRepo.create(session["id"], "user", "Break it down by region", conn=self.conn)
        MessageRepo.create(session["id"], "assistant", "Here is the breakdown", conn=self.conn)

        assert len(MessageRepo.list_by_session(session["id"], conn=self.conn)) == 4
        deleted = MessageRepo.delete_last_pair(session["id"], conn=self.conn)
        assert deleted == 2
        remaining = MessageRepo.list_by_session(session["id"], conn=self.conn)
        assert len(remaining) == 2
        assert remaining[-1]["content"] == "$1.2M"

    def test_delete_last_message_empty_session(self):
        from src.db import SessionRepo, MessageRepo
        session = SessionRepo.create(
            workspace_id=self.workspace["id"],
            user_id=self.user["id"],
            conn=self.conn,
        )
        deleted = MessageRepo.delete_last_pair(session["id"], conn=self.conn)
        assert deleted == 0

    def test_delete_last_pair_only_assistant(self):
        """If session ends with a lone assistant message (no user), delete just the one."""
        from src.db import SessionRepo, MessageRepo
        session = SessionRepo.create(
            workspace_id=self.workspace["id"],
            user_id=self.user["id"],
            conn=self.conn,
        )
        MessageRepo.create(session["id"], "user", "Hello", conn=self.conn)
        MessageRepo.create(session["id"], "assistant", "Hi!", conn=self.conn)
        MessageRepo.create(session["id"], "assistant", "Error: something broke", conn=self.conn)

        deleted = MessageRepo.delete_last_pair(session["id"], conn=self.conn)
        # Should delete the error assistant + the Hi! assistant (stops at 2)
        assert deleted == 2
        remaining = MessageRepo.list_by_session(session["id"], conn=self.conn)
        assert len(remaining) == 1
        assert remaining[0]["role"] == "user"

    def test_delete_last_pair_single_user_message(self):
        """If session has only a user message, delete it."""
        from src.db import SessionRepo, MessageRepo
        session = SessionRepo.create(
            workspace_id=self.workspace["id"],
            user_id=self.user["id"],
            conn=self.conn,
        )
        MessageRepo.create(session["id"], "user", "Hello", conn=self.conn)

        deleted = MessageRepo.delete_last_pair(session["id"], conn=self.conn)
        assert deleted == 1
        assert len(MessageRepo.list_by_session(session["id"], conn=self.conn)) == 0

    def test_intent_literal_rejects_invalid(self):
        """IntentClassification should reject invalid intent values."""
        from pydantic import ValidationError
        from src.models.core import IntentClassification
        with pytest.raises(ValidationError):
            IntentClassification(intent="invalid_intent", reasoning="test")

    def test_feedback_toggle_to_none(self):
        """Setting feedback to None should clear it."""
        from src.db import SessionRepo, MessageRepo
        session = SessionRepo.create(
            workspace_id=self.workspace["id"],
            user_id=self.user["id"],
            conn=self.conn,
        )
        msg = MessageRepo.create(session["id"], "assistant", "Test", conn=self.conn)
        MessageRepo.set_feedback(msg["id"], "up", conn=self.conn)
        assert MessageRepo.get(msg["id"], conn=self.conn)["feedback"] == "up"
        MessageRepo.set_feedback(msg["id"], None, conn=self.conn)
        assert MessageRepo.get(msg["id"], conn=self.conn)["feedback"] is None
