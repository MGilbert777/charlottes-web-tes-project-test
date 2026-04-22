import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pytest
from unittest.mock import patch, AsyncMock
from src.bigquery.client import BigQueryClient


@patch.object(BigQueryClient, '_call_query', new_callable=AsyncMock)
def test_guarded_executor_read_only(mock_call_query):
    """Test that the GuardedExecutor blocks non-SELECT and forbidden queries."""
    mock_call_query.return_value = [{"col": "value"}]
    client = BigQueryClient()

    # Test guard 1: Must start with SELECT
    with pytest.raises(ValueError, match="Only SELECT queries are allowed"):
        client.execute_query("UPDATE my_table SET x = 1")

    with pytest.raises(ValueError, match="Only SELECT queries are allowed"):
        client.execute_query("INSERT INTO my_table VALUES (1)")

    # Test guard 2: Forbidden keywords
    with pytest.raises(ValueError, match="Query contains forbidden keyword"):
        client.execute_query("SELECT * FROM my_table; DROP TABLE my_table;")

    with pytest.raises(ValueError, match="Query contains forbidden keyword"):
        client.execute_query("SELECT * FROM my_table WHERE id IN (DELETE FROM logs)")

    with pytest.raises(ValueError, match="Query contains forbidden keyword"):
        client.execute_query("SELECT * FROM my_table -- drop table test")

    # Valid query should pass guards and call the MCP server
    df = client.execute_query("SELECT * FROM my_table")
    assert mock_call_query.called
    assert len(df) == 1
