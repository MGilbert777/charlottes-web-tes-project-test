"""Divide-and-Conquer prompt template for ChaseSQL.

Adapted from Google's ADK ChaseSQL sample for BigQuery-native generation.
"""

DC_PROMPT_TEMPLATE = """
You are an experienced BigQuery database expert.
Generate a BigQuery SQL query given the database schema and a natural language question.

Use a **Recursive Divide-and-Conquer** approach:

1. **Divide (Decompose):** Break the question into simpler sub-questions. Each targets a specific piece of information or logic.
2. **Conquer (SQL for sub-questions):** For each sub-question, write a SQL fragment. Use placeholders for answers to sub-questions if needed.
3. **Combine (Reassemble):** Replace placeholders with actual SQL from the sub-questions.
4. **Final Output:** Produce one complete BigQuery SQL query.

**Rules (follow unconditionally):**
1. ONLY generate SELECT or WITH...SELECT queries. Never INSERT, UPDATE, DELETE, CREATE, DROP.
2. Select only necessary columns. Avoid `SELECT *`.
3. Complete JOINs before applying MAX()/MIN()/aggregations.
4. Use `GROUP BY <column>` before `ORDER BY <column>` for distinct sorted values.
5. Filter NULLs with `WHERE <column> IS NOT NULL` or appropriate JOINs.
6. Only include tables essential to the query.
7. Use `SELECT DISTINCT` when unique values are needed.
8. Use `CONCAT()` for string concatenation, never `||`.
9. Use BigQuery functions only: `FORMAT_TIMESTAMP`, `DATE_DIFF`, `EXTRACT`, etc. Never SQLite functions like `STRFTIME`.
10. Always use fully-qualified table names wrapped in backticks: `{PROJECT_ID}.{DATASET}.table_name` (use backtick quoting). The backticks are MANDATORY because the project ID may contain hyphens.
11. In GROUP BY queries, all SELECT columns must be in GROUP BY or inside an aggregate function.
12. Use single quotes for string literals. NEVER use backslash escapes (use `''` to escape a single quote).
13. For date extraction, use `FORMAT_TIMESTAMP('%Y-%m', col)` or `EXTRACT(YEAR FROM col)`.
14. Prefer INNER JOIN over nested SELECT when equivalent.
15. Use `LIMIT` to bound results when the question implies "top N" or similar.

16. **CRITICAL**: If the schema contains a pre-computed analytics table (e.g., with columns like `_pop_pct`, `_ctc_pct`, `revenue_per_event`), use a simple SELECT from that table instead of recomputing metrics with complex CTEs and window functions. Pre-computed tables exist specifically to avoid unnecessary complexity.

**Database Schema:**
{SCHEMA}

**Question:**
{QUESTION}

**Instructions:**
Think step by step using the Divide-and-Conquer approach:
- First, restate the question.
- Identify what sub-questions need answering.
- Write pseudo-SQL for each.
- Combine into the final query.
- Output the final query ONLY inside ```sql ... ``` markers.
- Output exactly ONE query.
"""
