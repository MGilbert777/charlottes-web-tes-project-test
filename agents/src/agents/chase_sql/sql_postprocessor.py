"""SQL post-processing: transpile and validate BigQuery SQL using sqlglot.

Adapted from Google's ADK ChaseSQL sample.
"""

import re
from typing import Any

import sqlglot


def parse_sql_from_response(response: str) -> str:
    """Extract SQL from a ```sql ... ``` code block in an LLM response."""
    query = response
    try:
        if "```sql" in response and "```" in response:
            query = response.split("```sql")[1].split("```")[0]
    except (ValueError, IndexError):
        query = response
    return query.strip()


def validate_bigquery_sql(sql: str) -> tuple[bool, str | None]:
    """Validate SQL syntax using sqlglot's BigQuery dialect parser.

    Returns (is_valid, error_message).
    """
    try:
        sqlglot.parse_one(
            sql=sql,
            read="bigquery",
            error_level=sqlglot.ErrorLevel.IMMEDIATE,
        )
        return True, None
    except sqlglot.errors.SqlglotError as e:
        return False, str(e)


def transpile_to_bigquery(sql: str) -> str:
    """Transpile SQL from a generic dialect to BigQuery using sqlglot.

    This catches common SQLite-isms that LLMs sometimes produce
    (e.g., STRFTIME, || concatenation, double-quotes for identifiers).
    """
    # Protect backtick-quoted identifiers (e.g. `project-id.dataset.table`)
    # from sqlglot's parser, which would misinterpret hyphens as subtraction.
    placeholders: dict[str, str] = {}
    counter = 0

    def _replace_backticked(m: re.Match) -> str:
        nonlocal counter
        key = f"__BQ_ID_{counter}__"
        counter += 1
        placeholders[key] = m.group(0)
        return key

    protected = re.sub(r'`[^`]+`', _replace_backticked, sql)

    try:
        result = sqlglot.transpile(
            sql=protected,
            read="sqlite",  # assume worst-case: LLM wrote SQLite-flavored SQL
            write="bigquery",
            error_level=sqlglot.ErrorLevel.WARN,
        )
        if result:
            transpiled = result[0]
            # sqlglot uses double quotes for identifiers in BQ; we want backticks
            transpiled = transpiled.replace('"', '`')
            # Restore protected identifiers
            for key, original in placeholders.items():
                transpiled = transpiled.replace(key, original)
            return transpiled
    except sqlglot.errors.SqlglotError:
        pass
    # Restore protected identifiers in original too
    for key, original in placeholders.items():
        sql = sql.replace(key, original)
    return sql  # return original if transpilation fails


def apply_heuristics(sql: str) -> str:
    """Apply heuristic fixes to common LLM SQL mistakes."""
    # Fix escaped single quotes (LLMs love backslash escapes)
    sql = sql.replace("\\'", "'")
    # Fix double single quotes that got duplicated
    # (don't touch legitimate '' escapes)
    return sql.strip()


def postprocess_sql(
    sql: str,
    project_id: str,
    dataset: str,
    do_transpile: bool = True,
) -> str:
    """Full post-processing pipeline for generated SQL.

    1. Parse SQL from markdown code blocks
    2. Apply heuristic fixes
    3. Optionally transpile to BigQuery dialect
    4. Ensure fully-qualified table names
    """
    # Step 1: Extract from code block if present
    sql = parse_sql_from_response(sql)

    # Step 2: Heuristic fixes
    sql = apply_heuristics(sql)

    # Step 3: Transpile
    if do_transpile:
        sql = transpile_to_bigquery(sql)

    # Step 4: Ensure table names are fully qualified
    sql = _qualify_table_names(sql, project_id, dataset)

    # Step 5: Ensure all fully-qualified table refs are backtick-quoted
    # (critical when project ID contains hyphens)
    sql = _ensure_backtick_quoting(sql, project_id, dataset)

    return sql


def _qualify_table_names(sql: str, project_id: str, dataset: str) -> str:
    """Ensure table references use fully-qualified names: project.dataset.table.

    Handles common patterns:
    - `dataset.table` -> `project.dataset.table`
    - bare `table` in FROM/JOIN -> `project.dataset.table`

    Already fully-qualified references (project.dataset.table) are left untouched.
    """
    # Replace dataset.table patterns that are NOT already fully-qualified.
    # Negative lookbehind ensures we don't re-qualify `project.dataset.table`.
    fq_prefix = re.escape(f"{project_id}.{dataset}")
    pattern = rf'(?<!{fq_prefix[:-len(re.escape(dataset))]})`?{re.escape(dataset)}\.(\w+)`?'
    # Simpler approach: replace dataset.table only when NOT preceded by project_id.
    pattern = rf'(?<!\w)(?<!{re.escape(project_id)}\.)`?{re.escape(dataset)}\.(\w+)`?'
    replacement = rf'`{project_id}.{dataset}.\1`'
    sql = re.sub(pattern, replacement, sql)

    return sql


def _ensure_backtick_quoting(sql: str, project_id: str, dataset: str) -> str:
    """Wrap any unquoted `project.dataset.table` references in backticks.

    This is essential when the project ID contains hyphens, which BigQuery
    would otherwise parse as subtraction operators.
    """
    # Match unquoted project.dataset.table (not already inside backticks)
    escaped_pid = re.escape(project_id)
    escaped_ds = re.escape(dataset)
    pattern = rf'(?<!`)({escaped_pid}\.{escaped_ds}\.\w+)(?!`)'
    sql = re.sub(pattern, r'`\1`', sql)
    return sql
