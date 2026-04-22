import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pytest
from src.db.models import init_db
from src.db.repository import (
    UserRepo, WorkspaceRepo, SemanticGlossaryRepo,
    SessionRepo, MessageRepo, SavedChartRepo, DashboardRepo,
)


@pytest.fixture
def db():
    """Fresh in-memory database for each test."""
    conn = init_db(":memory:")
    yield conn
    conn.close()


@pytest.fixture
def user(db):
    return UserRepo.create("alice@test.com", role="Admin", conn=db)


@pytest.fixture
def workspace(db, user):
    return WorkspaceRepo.create("Test Workspace", owner_id=user["id"], conn=db)


@pytest.fixture
def session(db, workspace, user):
    return SessionRepo.create(workspace["id"], user["id"], title="Test Session", conn=db)


# --- Users ---

class TestUserRepo:
    def test_create_and_get(self, db):
        user = UserRepo.create("bob@test.com", conn=db)
        assert user["email"] == "bob@test.com"
        assert user["role"] == "Viewer"

        fetched = UserRepo.get(user["id"], conn=db)
        assert fetched["email"] == "bob@test.com"

    def test_get_by_email(self, db):
        UserRepo.create("carol@test.com", conn=db)
        found = UserRepo.get_by_email("carol@test.com", conn=db)
        assert found is not None
        assert found["email"] == "carol@test.com"

    def test_get_by_email_not_found(self, db):
        assert UserRepo.get_by_email("nobody@test.com", conn=db) is None

    def test_list_all(self, db):
        UserRepo.create("a@test.com", conn=db)
        UserRepo.create("b@test.com", conn=db)
        users = UserRepo.list_all(conn=db)
        assert len(users) == 2

    def test_unique_email(self, db):
        UserRepo.create("dup@test.com", conn=db)
        with pytest.raises(Exception):
            UserRepo.create("dup@test.com", conn=db)

    def test_role_check(self, db):
        admin = UserRepo.create("admin@test.com", role="Admin", conn=db)
        assert admin["role"] == "Admin"


# --- Workspaces ---

class TestWorkspaceRepo:
    def test_create_and_get(self, db, user):
        ws = WorkspaceRepo.create("Analytics", owner_id=user["id"], conn=db)
        assert ws["name"] == "Analytics"
        assert ws["owner_id"] == user["id"]

    def test_list_by_owner(self, db, user):
        WorkspaceRepo.create("WS1", owner_id=user["id"], conn=db)
        WorkspaceRepo.create("WS2", owner_id=user["id"], conn=db)
        workspaces = WorkspaceRepo.list_by_owner(user["id"], conn=db)
        assert len(workspaces) == 2


# --- Semantic Glossary ---

class TestSemanticGlossaryRepo:
    def test_create_and_list(self, db, workspace):
        SemanticGlossaryRepo.create(
            workspace["id"], "orders", "total_amount",
            friendly_name="Total Amount",
            description="Sum of order amounts",
            is_metric=True,
            sql_expression="SUM(total_amount)",
            conn=db,
        )
        SemanticGlossaryRepo.create(
            workspace["id"], "orders", "order_id",
            friendly_name="Order ID",
            conn=db,
        )
        entries = SemanticGlossaryRepo.list_by_workspace(workspace["id"], conn=db)
        assert len(entries) == 2

    def test_list_by_table(self, db, workspace):
        SemanticGlossaryRepo.create(workspace["id"], "orders", "col1", conn=db)
        SemanticGlossaryRepo.create(workspace["id"], "users", "col2", conn=db)
        orders_cols = SemanticGlossaryRepo.list_by_table(workspace["id"], "orders", conn=db)
        assert len(orders_cols) == 1

    def test_get_metrics(self, db, workspace):
        SemanticGlossaryRepo.create(workspace["id"], "t", "revenue", is_metric=True, conn=db)
        SemanticGlossaryRepo.create(workspace["id"], "t", "name", is_metric=False, conn=db)
        metrics = SemanticGlossaryRepo.get_metrics(workspace["id"], conn=db)
        assert len(metrics) == 1
        assert metrics[0]["column_name"] == "revenue"

    def test_to_prompt_context(self, db, workspace):
        SemanticGlossaryRepo.create(
            workspace["id"], "orders", "revenue",
            friendly_name="Revenue",
            description="Total revenue",
            is_metric=True,
            sql_expression="SUM(revenue)",
            conn=db,
        )
        ctx = SemanticGlossaryRepo.to_prompt_context(workspace["id"], conn=db)
        assert "Table: orders" in ctx
        assert "Revenue" in ctx
        assert "[METRIC]" in ctx
        assert "SUM(revenue)" in ctx

    def test_to_prompt_context_empty(self, db, workspace):
        ctx = SemanticGlossaryRepo.to_prompt_context(workspace["id"], conn=db)
        assert "No semantic glossary" in ctx


# --- Sessions ---

class TestSessionRepo:
    def test_create_and_get(self, db, workspace, user):
        s = SessionRepo.create(workspace["id"], user["id"], title="My Session", conn=db)
        assert s["title"] == "My Session"

        fetched = SessionRepo.get(s["id"], conn=db)
        assert fetched["title"] == "My Session"

    def test_list_by_workspace(self, db, workspace, user):
        SessionRepo.create(workspace["id"], user["id"], conn=db)
        SessionRepo.create(workspace["id"], user["id"], conn=db)
        sessions = SessionRepo.list_by_workspace(workspace["id"], conn=db)
        assert len(sessions) == 2

    def test_update_title(self, db, workspace, user):
        s = SessionRepo.create(workspace["id"], user["id"], title="Old", conn=db)
        SessionRepo.update_title(s["id"], "New Title", conn=db)
        updated = SessionRepo.get(s["id"], conn=db)
        assert updated["title"] == "New Title"

    def test_touch(self, db, workspace, user):
        s = SessionRepo.create(workspace["id"], user["id"], conn=db)
        original = SessionRepo.get(s["id"], conn=db)["last_active_at"]
        SessionRepo.touch(s["id"], conn=db)
        updated = SessionRepo.get(s["id"], conn=db)["last_active_at"]
        assert updated >= original


# --- Messages ---

class TestMessageRepo:
    def test_create_and_list(self, db, session):
        MessageRepo.create(session["id"], "user", "Hello", conn=db)
        MessageRepo.create(session["id"], "assistant", "Hi there!", generated_sql="SELECT 1", conn=db)
        msgs = MessageRepo.list_by_session(session["id"], conn=db)
        assert len(msgs) == 2
        assert msgs[0]["role"] == "user"
        assert msgs[1]["role"] == "assistant"
        assert msgs[1]["generated_sql"] == "SELECT 1"

    def test_message_touches_session(self, db, session):
        original = SessionRepo.get(session["id"], conn=db)["last_active_at"]
        MessageRepo.create(session["id"], "user", "Ping", conn=db)
        updated = SessionRepo.get(session["id"], conn=db)["last_active_at"]
        assert updated >= original

    def test_invalid_role(self, db, session):
        with pytest.raises(Exception):
            MessageRepo.create(session["id"], "system", "bad role", conn=db)


# --- Saved Charts ---

class TestSavedChartRepo:
    def test_create_and_get(self, db, workspace, user, session):
        spec = {"mark": "bar", "encoding": {"x": {"field": "a"}}}
        chart = SavedChartRepo.create(
            workspace["id"], "Sales Chart", spec,
            created_by=user["id"], executed_sql="SELECT 1",
            session_id=session["id"], conn=db,
        )
        assert chart["title"] == "Sales Chart"
        assert chart["vega_spec"] == spec  # Should be parsed back from JSON

    def test_list_by_workspace(self, db, workspace, user):
        SavedChartRepo.create(workspace["id"], "C1", {"mark": "bar"}, user["id"], conn=db)
        SavedChartRepo.create(workspace["id"], "C2", {"mark": "line"}, user["id"], conn=db)
        charts = SavedChartRepo.list_by_workspace(workspace["id"], conn=db)
        assert len(charts) == 2

    def test_delete(self, db, workspace, user):
        chart = SavedChartRepo.create(workspace["id"], "Temp", {"mark": "bar"}, user["id"], conn=db)
        SavedChartRepo.delete(chart["id"], conn=db)
        assert SavedChartRepo.get(chart["id"], conn=db) is None


# --- Dashboards ---

class TestDashboardRepo:
    def test_create_and_get(self, db, workspace, user):
        dash = DashboardRepo.create(
            workspace["id"], "Main Dashboard", user["id"],
            layout_config={"columns": 2}, conn=db,
        )
        assert dash["title"] == "Main Dashboard"
        assert dash["layout_config"] == {"columns": 2}

    def test_add_and_get_charts(self, db, workspace, user):
        dash = DashboardRepo.create(workspace["id"], "Dash", user["id"], conn=db)
        c1 = SavedChartRepo.create(workspace["id"], "C1", {"mark": "bar"}, user["id"], conn=db)
        c2 = SavedChartRepo.create(workspace["id"], "C2", {"mark": "line"}, user["id"], conn=db)

        DashboardRepo.add_chart(dash["id"], c1["id"], position_index=0, conn=db)
        DashboardRepo.add_chart(dash["id"], c2["id"], position_index=1, conn=db)

        charts = DashboardRepo.get_charts(dash["id"], conn=db)
        assert len(charts) == 2
        assert charts[0]["title"] == "C1"
        assert charts[0]["position_index"] == 0
        assert charts[1]["title"] == "C2"

    def test_remove_chart(self, db, workspace, user):
        dash = DashboardRepo.create(workspace["id"], "Dash", user["id"], conn=db)
        chart = SavedChartRepo.create(workspace["id"], "C1", {"mark": "bar"}, user["id"], conn=db)
        DashboardRepo.add_chart(dash["id"], chart["id"], conn=db)
        DashboardRepo.remove_chart(dash["id"], chart["id"], conn=db)
        assert len(DashboardRepo.get_charts(dash["id"], conn=db)) == 0

    def test_delete_dashboard(self, db, workspace, user):
        dash = DashboardRepo.create(workspace["id"], "Temp", user["id"], conn=db)
        DashboardRepo.delete(dash["id"], conn=db)
        assert DashboardRepo.get(dash["id"], conn=db) is None

    def test_list_by_workspace(self, db, workspace, user):
        DashboardRepo.create(workspace["id"], "D1", user["id"], conn=db)
        DashboardRepo.create(workspace["id"], "D2", user["id"], conn=db)
        dashboards = DashboardRepo.list_by_workspace(workspace["id"], conn=db)
        assert len(dashboards) == 2

    def test_cascade_delete_chart_removes_from_dashboard(self, db, workspace, user):
        dash = DashboardRepo.create(workspace["id"], "Dash", user["id"], conn=db)
        chart = SavedChartRepo.create(workspace["id"], "C1", {"mark": "bar"}, user["id"], conn=db)
        DashboardRepo.add_chart(dash["id"], chart["id"], conn=db)
        SavedChartRepo.delete(chart["id"], conn=db)
        assert len(DashboardRepo.get_charts(dash["id"], conn=db)) == 0
