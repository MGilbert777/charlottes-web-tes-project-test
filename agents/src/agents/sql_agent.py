from pydantic_ai import Agent, RunContext
from src.models.core import SQLGenerationResponse
from src.bigquery.client import BigQueryClient
from src.config import settings, model
from typing import Dict, Any
import json
import os

# Define the agent
# We use SQLGenerationResponse as result_type to ensure structured output
sql_agent = Agent(
    model,
    output_type=SQLGenerationResponse,
    deps_type=BigQueryClient,
    system_prompt=(
        "You are an expert BigQuery data analyst."
        "Your job is to translate natural language questions into valid BigQuery SQL queries."
        "You must follow these rules:\n"
        "1. ONLY generate SELECT queries. Do not use INSERT, UPDATE, DELETE, CREATE, etc.\n"
        "2. Use the schema provided by the `get_schema` tool and the `lookup_schema_context` tool to understand table names, column meanings, and joins.\n"
        "3. If you need to filter on specific string values (e.g., event types, categories) and are not sure of the exact spelling or values, use the `get_distinct_values` tool to check them.\n"
        "4. Ensure the SQL is valid for BigQuery.\n"
        "5. Always use the `validate_query` tool to check your SQL before finalizing the answer.\n"
        "6. If the query is invalid, correct it and try again.\n"
        "7. Return the final answer with the SQL and explanation.\n"
        "8. NEVER use backslash escapes in SQL strings. BigQuery uses single quotes for strings "
        "(e.g., WHERE status = 'Complete'). Do NOT escape quotes with backslashes."
    )
)

@sql_agent.tool
def get_schema(ctx: RunContext[BigQueryClient]) -> str:
    """Get the schema summary of the dataset to understand available tables and columns."""
    return ctx.deps.get_schema_summary()

@sql_agent.tool
def validate_query(ctx: RunContext[BigQueryClient], sql: str) -> str:
    """Validate the SQL query using dry run. 
    Returns a message indicating if valid or the error.
    Use this to self-correct if the query fails.
    """
    result = ctx.deps.dry_run(sql)
    print(f"DEBUG: dry_run result: {result}")
    if result["valid"]:
        return f"Query is valid. Will process {result['total_bytes_processed']} bytes."
    else:
        return f"Query is invalid: {result['error']}. Please correct the SQL."

import re
from typing import List

@sql_agent.tool
def get_distinct_values(ctx: RunContext[BigQueryClient], table_name: str, column_name: str, limit: int = 10) -> List[Any]:
    """Get distinct values for a column in a table in the current dataset.
    Use this when you need to know the specific values in a column (e.g., event types, categories) to filter correctly.
    """
    if not re.match(r'^[a-zA-Z0-9_-]+$', table_name):
        raise ValueError("Invalid table name.")
    if not re.match(r'^[a-zA-Z0-9_-]+$', column_name):
        raise ValueError("Invalid column name.")
        
    sql = f"SELECT DISTINCT {column_name} FROM `{ctx.deps.project_id}.{ctx.deps.dataset_name}.{table_name}` LIMIT {limit}"
    try:
        df = ctx.deps.execute_query(sql)
        return df[column_name].tolist()
    except Exception as e:
        return [f"Error: {e}"]

@sql_agent.tool
def lookup_schema_context(ctx: RunContext[BigQueryClient], table_name: str) -> str:
    """Lookup semantic descriptions and common joins for a specific table from the schema context file.
    Use this when you need more context about what a table or column means, or how to join them.
    """
    current_dir = os.path.dirname(os.path.abspath(__file__))
    file_path = os.path.join(current_dir, "..", "schema_context.json")
    
    try:
        with open(file_path, 'r') as f:
            context = json.load(f)
            
        if table_name in context:
            return json.dumps(context[table_name], indent=2)
        else:
            return f"No context found for table: {table_name}"
    except FileNotFoundError:
        return "Schema context file not found."
    except Exception as e:
        return f"Error reading schema context: {e}"
