"""Repository layer — CRUD operations for every entity."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

from src.db.models import get_db, new_id


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _row_to_dict(row: sqlite3.Row | None) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    return dict(row)


def _rows_to_list(rows: list) -> List[Dict[str, Any]]:
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

class UserRepo:
    @staticmethod
    def create(email: str, role: str = "Viewer", conn: sqlite3.Connection | None = None) -> Dict[str, Any]:
        conn = conn or get_db()
        uid = new_id()
        conn.execute(
            "INSERT INTO users (id, email, role) VALUES (?, ?, ?)",
            (uid, email, role),
        )
        conn.commit()
        return UserRepo.get(uid, conn=conn)

    @staticmethod
    def get(user_id: str, conn: sqlite3.Connection | None = None) -> Optional[Dict[str, Any]]:
        conn = conn or get_db()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _row_to_dict(row)

    @staticmethod
    def get_by_email(email: str, conn: sqlite3.Connection | None = None) -> Optional[Dict[str, Any]]:
        conn = conn or get_db()
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        return _row_to_dict(row)

    @staticmethod
    def list_all(conn: sqlite3.Connection | None = None) -> List[Dict[str, Any]]:
        conn = conn or get_db()
        return _rows_to_list(conn.execute("SELECT * FROM users ORDER BY created_at").fetchall())


# ---------------------------------------------------------------------------
# Workspaces
# ---------------------------------------------------------------------------

class WorkspaceRepo:
    @staticmethod
    def create(name: str, owner_id: str, conn: sqlite3.Connection | None = None) -> Dict[str, Any]:
        conn = conn or get_db()
        wid = new_id()
        conn.execute(
            "INSERT INTO workspaces (id, name, owner_id) VALUES (?, ?, ?)",
            (wid, name, owner_id),
        )
        conn.commit()
        return WorkspaceRepo.get(wid, conn=conn)

    @staticmethod
    def get(workspace_id: str, conn: sqlite3.Connection | None = None) -> Optional[Dict[str, Any]]:
        conn = conn or get_db()
        row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
        return _row_to_dict(row)

    @staticmethod
    def list_by_owner(owner_id: str, conn: sqlite3.Connection | None = None) -> List[Dict[str, Any]]:
        conn = conn or get_db()
        return _rows_to_list(
            conn.execute("SELECT * FROM workspaces WHERE owner_id = ? ORDER BY created_at", (owner_id,)).fetchall()
        )


# ---------------------------------------------------------------------------
# Semantic Glossary
# ---------------------------------------------------------------------------

class SemanticGlossaryRepo:
    @staticmethod
    def create(
        workspace_id: str,
        table_name: str,
        column_name: str,
        friendly_name: str | None = None,
        description: str | None = None,
        is_metric: bool = False,
        sql_expression: str | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> Dict[str, Any]:
        conn = conn or get_db()
        gid = new_id()
        conn.execute(
            "INSERT INTO semantic_glossary (id, workspace_id, table_name, column_name, friendly_name, description, is_metric, sql_expression) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (gid, workspace_id, table_name, column_name, friendly_name, description, int(is_metric), sql_expression),
        )
        conn.commit()
        return SemanticGlossaryRepo.get(gid, conn=conn)

    @staticmethod
    def get(entry_id: str, conn: sqlite3.Connection | None = None) -> Optional[Dict[str, Any]]:
        conn = conn or get_db()
        row = conn.execute("SELECT * FROM semantic_glossary WHERE id = ?", (entry_id,)).fetchone()
        return _row_to_dict(row)

    @staticmethod
    def list_by_workspace(workspace_id: str, conn: sqlite3.Connection | None = None) -> List[Dict[str, Any]]:
        conn = conn or get_db()
        return _rows_to_list(
            conn.execute(
                "SELECT * FROM semantic_glossary WHERE workspace_id = ? ORDER BY table_name, column_name",
                (workspace_id,),
            ).fetchall()
        )

    @staticmethod
    def list_by_table(workspace_id: str, table_name: str, conn: sqlite3.Connection | None = None) -> List[Dict[str, Any]]:
        conn = conn or get_db()
        return _rows_to_list(
            conn.execute(
                "SELECT * FROM semantic_glossary WHERE workspace_id = ? AND table_name = ? ORDER BY column_name",
                (workspace_id, table_name),
            ).fetchall()
        )

    @staticmethod
    def get_metrics(workspace_id: str, conn: sqlite3.Connection | None = None) -> List[Dict[str, Any]]:
        conn = conn or get_db()
        return _rows_to_list(
            conn.execute(
                "SELECT * FROM semantic_glossary WHERE workspace_id = ? AND is_metric = 1",
                (workspace_id,),
            ).fetchall()
        )

    @staticmethod
    def to_prompt_context(workspace_id: str, conn: sqlite3.Connection | None = None) -> str:
        """Generate a schema context string for the SQL agent prompt."""
        entries = SemanticGlossaryRepo.list_by_workspace(workspace_id, conn=conn)
        if not entries:
            return "No semantic glossary entries available."
        lines = []
        current_table = None
        for e in entries:
            if e["table_name"] != current_table:
                current_table = e["table_name"]
                lines.append(f"\nTable: {current_table}")
            name = e["friendly_name"] or e["column_name"]
            desc = f" — {e['description']}" if e["description"] else ""
            metric = " [METRIC]" if e["is_metric"] else ""
            expr = f" (SQL: {e['sql_expression']})" if e["sql_expression"] else ""
            lines.append(f"  - {name} ({e['column_name']}){desc}{metric}{expr}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

class SessionRepo:
    @staticmethod
    def create(
        workspace_id: str, user_id: str, title: str | None = None, conn: sqlite3.Connection | None = None
    ) -> Dict[str, Any]:
        conn = conn or get_db()
        sid = new_id()
        conn.execute(
            "INSERT INTO sessions (id, workspace_id, user_id, title) VALUES (?, ?, ?, ?)",
            (sid, workspace_id, user_id, title),
        )
        conn.commit()
        return SessionRepo.get(sid, conn=conn)

    @staticmethod
    def get(session_id: str, conn: sqlite3.Connection | None = None) -> Optional[Dict[str, Any]]:
        conn = conn or get_db()
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return _row_to_dict(row)

    @staticmethod
    def list_by_workspace(workspace_id: str, conn: sqlite3.Connection | None = None) -> List[Dict[str, Any]]:
        conn = conn or get_db()
        return _rows_to_list(
            conn.execute(
                "SELECT * FROM sessions WHERE workspace_id = ? ORDER BY last_active_at DESC",
                (workspace_id,),
            ).fetchall()
        )

    @staticmethod
    def update_title(session_id: str, title: str, conn: sqlite3.Connection | None = None) -> None:
        conn = conn or get_db()
        conn.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, session_id))
        conn.commit()

    @staticmethod
    def touch(session_id: str, conn: sqlite3.Connection | None = None) -> None:
        conn = conn or get_db()
        conn.execute(
            "UPDATE sessions SET last_active_at = CURRENT_TIMESTAMP WHERE id = ?",
            (session_id,),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------

class MessageRepo:
    @staticmethod
    def create(
        session_id: str,
        role: str,
        content: str,
        generated_sql: str | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> Dict[str, Any]:
        conn = conn or get_db()
        mid = new_id()
        conn.execute(
            "INSERT INTO messages (id, session_id, role, content, generated_sql) VALUES (?, ?, ?, ?, ?)",
            (mid, session_id, role, content, generated_sql),
        )
        conn.commit()
        SessionRepo.touch(session_id, conn=conn)
        return MessageRepo.get(mid, conn=conn)

    @staticmethod
    def get(message_id: str, conn: sqlite3.Connection | None = None) -> Optional[Dict[str, Any]]:
        conn = conn or get_db()
        row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
        return _row_to_dict(row)

    @staticmethod
    def list_by_session(session_id: str, conn: sqlite3.Connection | None = None) -> List[Dict[str, Any]]:
        conn = conn or get_db()
        return _rows_to_list(
            conn.execute(
                "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at",
                (session_id,),
            ).fetchall()
        )

    @staticmethod
    def set_feedback(message_id: str, feedback: str | None, conn: sqlite3.Connection | None = None) -> None:
        """Set or clear feedback on a message. Pass None to clear."""
        conn = conn or get_db()
        conn.execute("UPDATE messages SET feedback = ? WHERE id = ?", (feedback, message_id))
        conn.commit()

    @staticmethod
    def delete_last_pair(session_id: str, conn: sqlite3.Connection | None = None) -> int:
        """Delete the last user+assistant message pair. Returns number of rows deleted.

        Walks backwards from the end of the conversation, collecting at most
        one assistant message and one user message (the pair). Stops as soon
        as two messages have been collected, or when it hits a user message.
        """
        conn = conn or get_db()
        messages = MessageRepo.list_by_session(session_id, conn=conn)
        if not messages:
            return 0
        to_delete: list[str] = []
        # Walk backwards: collect the last assistant then its preceding user
        for msg in reversed(messages):
            to_delete.append(msg["id"])
            if msg["role"] == "user" or len(to_delete) >= 2:
                break
        for mid in to_delete:
            conn.execute("DELETE FROM messages WHERE id = ?", (mid,))
        conn.commit()
        return len(to_delete)


# ---------------------------------------------------------------------------
# Saved Charts
# ---------------------------------------------------------------------------

class SavedChartRepo:
    @staticmethod
    def create(
        workspace_id: str,
        title: str,
        vega_spec: Dict[str, Any],
        created_by: str,
        executed_sql: str | None = None,
        session_id: str | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> Dict[str, Any]:
        conn = conn or get_db()
        cid = new_id()
        conn.execute(
            "INSERT INTO saved_charts (id, workspace_id, session_id, title, vega_spec, executed_sql, created_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (cid, workspace_id, session_id, title, json.dumps(vega_spec), executed_sql, created_by),
        )
        conn.commit()
        return SavedChartRepo.get(cid, conn=conn)

    @staticmethod
    def get(chart_id: str, conn: sqlite3.Connection | None = None) -> Optional[Dict[str, Any]]:
        conn = conn or get_db()
        row = conn.execute("SELECT * FROM saved_charts WHERE id = ?", (chart_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["vega_spec"] = json.loads(d["vega_spec"])
        return d

    @staticmethod
    def list_by_workspace(workspace_id: str, conn: sqlite3.Connection | None = None) -> List[Dict[str, Any]]:
        conn = conn or get_db()
        rows = _rows_to_list(
            conn.execute(
                "SELECT * FROM saved_charts WHERE workspace_id = ? ORDER BY created_at DESC",
                (workspace_id,),
            ).fetchall()
        )
        for r in rows:
            r["vega_spec"] = json.loads(r["vega_spec"])
        return rows

    @staticmethod
    def delete(chart_id: str, conn: sqlite3.Connection | None = None) -> None:
        conn = conn or get_db()
        conn.execute("DELETE FROM saved_charts WHERE id = ?", (chart_id,))
        conn.commit()


# ---------------------------------------------------------------------------
# Dashboards
# ---------------------------------------------------------------------------

class DashboardRepo:
    @staticmethod
    def create(
        workspace_id: str,
        title: str,
        created_by: str,
        layout_config: Dict[str, Any] | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> Dict[str, Any]:
        conn = conn or get_db()
        did = new_id()
        conn.execute(
            "INSERT INTO dashboards (id, workspace_id, title, layout_config, created_by) VALUES (?, ?, ?, ?, ?)",
            (did, workspace_id, title, json.dumps(layout_config) if layout_config else None, created_by),
        )
        conn.commit()
        return DashboardRepo.get(did, conn=conn)

    @staticmethod
    def get(dashboard_id: str, conn: sqlite3.Connection | None = None) -> Optional[Dict[str, Any]]:
        conn = conn or get_db()
        row = conn.execute("SELECT * FROM dashboards WHERE id = ?", (dashboard_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["layout_config"] = json.loads(d["layout_config"]) if d["layout_config"] else None
        return d

    @staticmethod
    def list_by_workspace(workspace_id: str, conn: sqlite3.Connection | None = None) -> List[Dict[str, Any]]:
        conn = conn or get_db()
        rows = _rows_to_list(
            conn.execute(
                "SELECT * FROM dashboards WHERE workspace_id = ? ORDER BY created_at DESC",
                (workspace_id,),
            ).fetchall()
        )
        for r in rows:
            r["layout_config"] = json.loads(r["layout_config"]) if r["layout_config"] else None
        return rows

    @staticmethod
    def add_chart(dashboard_id: str, chart_id: str, position_index: int = 0, conn: sqlite3.Connection | None = None) -> None:
        conn = conn or get_db()
        conn.execute(
            "INSERT OR REPLACE INTO dashboard_charts (dashboard_id, chart_id, position_index) VALUES (?, ?, ?)",
            (dashboard_id, chart_id, position_index),
        )
        conn.commit()

    @staticmethod
    def remove_chart(dashboard_id: str, chart_id: str, conn: sqlite3.Connection | None = None) -> None:
        conn = conn or get_db()
        conn.execute(
            "DELETE FROM dashboard_charts WHERE dashboard_id = ? AND chart_id = ?",
            (dashboard_id, chart_id),
        )
        conn.commit()

    @staticmethod
    def get_charts(dashboard_id: str, conn: sqlite3.Connection | None = None) -> List[Dict[str, Any]]:
        conn = conn or get_db()
        rows = _rows_to_list(
            conn.execute(
                "SELECT sc.*, dc.position_index FROM saved_charts sc "
                "JOIN dashboard_charts dc ON sc.id = dc.chart_id "
                "WHERE dc.dashboard_id = ? ORDER BY dc.position_index",
                (dashboard_id,),
            ).fetchall()
        )
        for r in rows:
            r["vega_spec"] = json.loads(r["vega_spec"])
        return rows

    @staticmethod
    def delete(dashboard_id: str, conn: sqlite3.Connection | None = None) -> None:
        conn = conn or get_db()
        conn.execute("DELETE FROM dashboards WHERE id = ?", (dashboard_id,))
        conn.commit()
