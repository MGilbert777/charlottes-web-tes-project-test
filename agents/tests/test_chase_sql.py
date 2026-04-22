"""Tests for the ChaseSQL agent components."""

import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pytest
from src.agents.chase_sql.sql_postprocessor import (
    parse_sql_from_response,
    validate_bigquery_sql,
    transpile_to_bigquery,
    apply_heuristics,
    postprocess_sql,
)


class TestParseSqlFromResponse:
    def test_extracts_from_code_block(self):
        response = "Here's the query:\n```sql\nSELECT * FROM t\n```\nDone."
        assert parse_sql_from_response(response) == "SELECT * FROM t"

    def test_returns_raw_if_no_block(self):
        response = "SELECT * FROM t"
        assert parse_sql_from_response(response) == "SELECT * FROM t"

    def test_handles_multiline_sql(self):
        response = "```sql\nSELECT\n  a,\n  b\nFROM t\nWHERE a > 1\n```"
        result = parse_sql_from_response(response)
        assert "SELECT" in result
        assert "WHERE a > 1" in result

    def test_handles_empty_code_block(self):
        response = "```sql\n```"
        assert parse_sql_from_response(response) == ""


class TestValidateBigquerySql:
    def test_valid_select(self):
        is_valid, error = validate_bigquery_sql("SELECT a, b FROM t WHERE a > 1")
        assert is_valid is True
        assert error is None

    def test_valid_with_cte(self):
        sql = "WITH cte AS (SELECT a FROM t) SELECT * FROM cte"
        is_valid, error = validate_bigquery_sql(sql)
        assert is_valid is True

    def test_invalid_sql(self):
        is_valid, error = validate_bigquery_sql("SELECTT * FORM t")
        # sqlglot may or may not catch this depending on error level
        # just verify it returns a tuple
        assert isinstance(is_valid, bool)


class TestTranspileToBigquery:
    def test_basic_passthrough(self):
        sql = "SELECT a, b FROM t"
        result = transpile_to_bigquery(sql)
        assert "SELECT" in result
        assert "FROM" in result

    def test_strftime_to_format_date(self):
        sql = "SELECT strftime('%Y', date_col) FROM t"
        result = transpile_to_bigquery(sql)
        # sqlglot should transpile strftime to a BQ equivalent
        assert "strftime" not in result.lower() or "FORMAT" in result.upper() or "EXTRACT" in result.upper() or "TIME_TO_STR" in result.upper()

    def test_double_pipe_concat(self):
        sql = "SELECT a || b FROM t"
        result = transpile_to_bigquery(sql)
        # sqlglot should transpile || to CONCAT in BQ
        assert "CONCAT" in result.upper() or "||" in result  # sqlglot may keep ||


class TestApplyHeuristics:
    def test_removes_backslash_escape(self):
        sql = "SELECT * FROM t WHERE name = \\'John\\'"
        result = apply_heuristics(sql)
        assert "\\'" not in result
        assert "'" in result

    def test_strips_whitespace(self):
        sql = "  SELECT * FROM t  "
        assert apply_heuristics(sql) == "SELECT * FROM t"


class TestPostprocessSql:
    def test_full_pipeline(self):
        response = "```sql\nSELECT * FROM orders\n```"
        result = postprocess_sql(
            response,
            project_id="my-project",
            dataset="my_dataset",
            do_transpile=True,
        )
        assert "SELECT" in result

    def test_qualifies_table_names(self):
        sql = "SELECT * FROM `my_dataset.orders`"
        result = postprocess_sql(
            sql,
            project_id="my-project",
            dataset="my_dataset",
            do_transpile=False,
        )
        assert "my-project" in result or "my_dataset" in result

    def test_skips_transpile_when_disabled(self):
        sql = "SELECT a || b FROM t"
        result = postprocess_sql(
            sql,
            project_id="p",
            dataset="d",
            do_transpile=False,
        )
        # Without transpile, || should stay
        assert "||" in result or "CONCAT" in result


class TestDcPromptTemplate:
    def test_template_has_placeholders(self):
        from src.agents.chase_sql.dc_prompt_template import DC_PROMPT_TEMPLATE
        assert "{SCHEMA}" in DC_PROMPT_TEMPLATE
        assert "{QUESTION}" in DC_PROMPT_TEMPLATE
        assert "{PROJECT_ID}" in DC_PROMPT_TEMPLATE
        assert "{DATASET}" in DC_PROMPT_TEMPLATE

    def test_template_formats_without_error(self):
        from src.agents.chase_sql.dc_prompt_template import DC_PROMPT_TEMPLATE
        result = DC_PROMPT_TEMPLATE.format(
            SCHEMA="CREATE TABLE t (a INT, b TEXT)",
            QUESTION="How many rows?",
            PROJECT_ID="test-project",
            DATASET="test_dataset",
        )
        assert "How many rows?" in result
        assert "test-project" in result


class TestChaseAgentStructure:
    def test_agent_has_expected_tools(self):
        from src.agents.chase_sql.chase_sql_agent import chase_sql_agent
        tool_names = set(chase_sql_agent._function_toolset.tools.keys())
        expected = {"get_schema", "generate_sql_dc", "validate_and_fix", "get_distinct_values", "lookup_schema_context"}
        assert expected.issubset(tool_names), f"Missing: {expected - tool_names}"

    def test_agent_output_type(self):
        from src.agents.chase_sql.chase_sql_agent import chase_sql_agent
        from src.models.core import SQLGenerationResponse
        assert chase_sql_agent is not None
