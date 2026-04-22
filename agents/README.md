# GenDash Agents

GenDash Agents is an AI-powered system that generates data dashboards and answers data questions from natural language. It leverages [Pydantic AI](https://github.com/pydantic/pydantic-ai) and Google's Gemini models (via Vertex AI) with intent-routed multi-agent orchestration to classify user queries, generate BigQuery SQL, and produce visualizations or text answers.

## Features

*   **Intent-Routed Conversation**: A lightweight classifier routes each query to the right tool — data Q&A, visualization, analytical (text + chart), chart refinement, or conversational.
*   **ChaseSQL (Divide-and-Conquer NL2SQL)**: State-of-the-art SQL generation that recursively decomposes complex questions into sub-queries, with BigQuery-specific post-processing and validation.
*   **Visualization Recommendation**: Suggests the best chart types and Vega-Lite configurations for the retrieved data.
*   **Floating Chat Widget**: A minimizable chat drawer overlaid on the dashboard for a conversational analytics experience.
*   **Golden Questions & Feedback**: Suggested starter queries and thumbs up/down feedback on responses.
*   **Interactive UI**: A Streamlit-based interface with session management, saved charts, and dashboard composition.
*   **Publish to Superset**: Export charts and dashboards to Apache Superset with automatic virtual dataset creation — each chart's SQL becomes a reusable Superset dataset backed by BigQuery.
*   **Vertex AI Integration**: Uses native Vertex AI authentication and Gemini models.

## Architecture

### Conversation Flow

```
  User Query
       │
       ▼
┌─────────────────────────────────────┐
│  Intent Classifier                  │
│  src/agents/intent_classifier.py    │
│                                     │
│  Lightweight pydantic-ai agent      │
│  (no tools, structured output)      │
│                                     │
│  Output: IntentClassification       │
│    - intent (one of 5 categories)   │
│    - reasoning                      │
│    - sql_hint (optional)            │
└────────────┬────────────────────────┘
             │
  ┌──────────┼──────────┬──────────────┬────────────────┐
  ▼          ▼          ▼              ▼                ▼
DATA_QA  VISUALIZATION  ANALYTICAL  VIZ_REFINEMENT  CONVERSATIONAL
  │          │          │              │                │
  ▼          ▼          ▼              ▼                ▼
ChaseSQL  ChaseSQL    ChaseSQL     Reuse prior       Direct LLM
  │          │          │           data/chart         response
  ▼          ▼          ▼              │
Text      Viz Agent   Viz Agent     Viz Agent
Answer    → Chart     + Text        → Chart
                      + Chart
```

### Intent Categories

| Intent | Description | Output |
|--------|-------------|--------|
| `data_qa` | Factual questions ("What was total revenue?") | Text answer |
| `visualization` | Chart requests ("Show a bar chart of sales by region") | Chart |
| `analytical` | Analysis questions ("How do sales compare across regions?") | Text + Chart |
| `viz_refinement` | Modify existing chart ("Make it a pie chart") | Updated chart |
| `conversational` | Schema/capability questions ("What tables do you have?") | Text |

### System Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                     Streamlit UI (app.py)                           │
│                                                                     │
│   ┌────────────────────┐          ┌──────────────────────────────┐ │
│   │  Floating Chat     │          │   Dashboard Preview          │ │
│   │  Widget (drawer)   │          │   (Vega-Lite charts)         │ │
│   │  - golden questions│          │   - intent badge             │ │
│   │  - thumbs feedback │          │   - text answer display      │ │
│   │  - CSV download    │          │   - save to dashboard        │ │
│   └──────┬─────────────┘          └──────────▲───────────────────┘ │
└──────────┼───────────────────────────────────┼─────────────────────┘
           │ user prompt                       │ chart spec + data
           ▼                                   │     + text answer
┌──────────────────────────────────────────────┴─────────────────────┐
│            Dashboard Orchestrator Agent                             │
│            src/agents/dashboard_agent.py                            │
│                                                                     │
│  Intent Classifier ──► route to tool:                              │
│                                                                     │
│  Tools:                                                            │
│  - query_and_answer        (data_qa)                               │
│  - query_and_visualize     (visualization)                         │
│  - query_analyze_and_visualize (analytical)                        │
│  - regenerate_visualization (viz_refinement)                       │
│  - explore_schema          (conversational)                        │
└────────┬──────────────────────────────┬────────────────────────────┘
         │                              │
         ▼                              ▼
┌─────────────────────────┐  ┌───────────────────────────┐
│  ChaseSQL Agent         │  │     Viz Agent              │
│  src/agents/chase_sql/  │  │  src/agents/viz_agent.py   │
│                         │  │                            │
│  Divide-and-Conquer     │  │  Tools:                    │
│  NL2SQL approach:       │  │  - lookup_viz_skill        │
│                         │  │    (viz_skills.json)       │
│  Tools:                 │  │                            │
│  - get_schema           │  │  Output: Vega-Lite spec    │
│  - generate_sql_dc      │  └────────────────────────────┘
│    (Gemini direct call) │
│  - validate_and_fix     │
│    (sqlglot + dry run)  │
│  - get_distinct_values  │
│  - lookup_schema_context│
│    (schema_context.json)│
└────────────┬────────────┘
             │
             ▼
┌───────────────────────────────────────┐
│       BigQuery Client (MCP)           │
│       src/bigquery/client.py          │
│                                       │
│  execute_query()  ──► MCP "query"     │
│  dry_run()        ──► MCP "dry_run"   │
│  get_schema_summary() ──► query       │
│         (INFORMATION_SCHEMA)          │
└───────────────┬───────────────────────┘
                │ stdio (node process)
                ▼
┌───────────────────────────────────────┐
│    BigQuery MCP Server (Node.js)      │
│    infra/bigquery-mcp-server/         │
│                                       │
│  Tools:                               │
│  ┌─────────┐  ┌──────────┐           │
│  │  query   │  │ dry_run  │           │
│  └────┬────┘  └────┬─────┘           │
│       │             │                 │
│  Resources:                           │
│  ┌──────────────────────────┐         │
│  │ bigquery://.../schema    │         │
│  │ (per-table schema URIs)  │         │
│  └──────────────────────────┘         │
└───────────────┬───────────────────────┘
                │ BigQuery API
                ▼
┌───────────────────────────────────────┐
│         Google BigQuery               │
│     (gendash_dataset)                 │
│                                       │
│  distribution_centers │ events        │
│  inventory_items      │ order_items   │
│  orders              │ products       │
│  users                                │
└───────────────────────────────────────┘

                    ┌──── Publish to Superset ────┐
                    │                              │
                    ▼                              ▼
┌───────────────────────────────┐  ┌───────────────────────────────┐
│   Superset MCP Server         │  │  Superset REST API            │
│   (streamable-http :5008)     │  │  (:8088)                      │
│                               │  │                               │
│   generate_chart              │  │  POST /api/v1/dataset/        │
│   generate_dashboard          │  │  (create virtual datasets)    │
│   list_charts / list_datasets │  │                               │
└───────────────┬───────────────┘  └───────────────┬───────────────┘
                │                                  │
                └──────────────┬───────────────────┘
                               ▼
                ┌───────────────────────────────┐
                │      Apache Superset          │
                │  Charts + Dashboards +        │
                │  Virtual Datasets (SQL→BQ)    │
                └───────────────────────────────┘
```

### Components

1.  **Intent Classifier** (`src/agents/intent_classifier.py`): A lightweight pydantic-ai agent with no tools that classifies user queries into one of five intent categories using structured output. Runs before the orchestrator to determine the right tool to invoke.
2.  **Dashboard Orchestrator** (`src/agents/dashboard_agent.py`): Routes classified intents to intent-specific tools. Each tool composes the right sub-agents (ChaseSQL for SQL, Viz Agent for charts) and shapes the output (text, chart, or both).
3.  **ChaseSQL Agent** (`src/agents/chase_sql/`): State-of-the-art NL2SQL using the Divide-and-Conquer approach. Recursively decomposes complex questions into sub-queries with pseudo-SQL, assembles them bottom-up, then validates with sqlglot static analysis and BigQuery dry runs. Uses direct Gemini calls for the DC generation step.
4.  **Viz Agent** (`src/agents/viz_agent.py`): Generates Vega-Lite chart specifications. Uses `viz_skills.json` for premium themes and chart examples.
5.  **BigQuery Client** (`src/bigquery/client.py`): MCP client that communicates with the BigQuery MCP server over stdio. Provides `execute_query()`, `dry_run()`, and `get_schema_summary()` with read-only SQL guards.
6.  **BigQuery MCP Server** (`infra/bigquery-mcp-server/`): Node.js server ([ergut/mcp-bigquery-server](https://github.com/ergut/mcp-bigquery-server)) exposing `query` and `dry_run` tools plus per-table schema resources via the Model Context Protocol.
7.  **Superset Client** (`src/superset/client.py`): Dual-protocol client that talks to Superset's MCP server (for chart/dashboard generation) and REST API (for creating virtual datasets). Handles JWT + CSRF authentication automatically.
8.  **Vega-to-Superset Converter** (`src/superset/vega_to_superset.py`): Translates Vega-Lite chart specs into Superset's `generate_chart` config format, mapping mark types, encoding channels, and aggregates.

### Data Flow
To ensure consistent data handling, DataFrames are maintained in memory across the orchestration lifecycle using Pydantic AI's Dependencies (`DashboardDeps`), keeping large datasets out of the model prompts.

### Publish to Superset

The Streamlit UI serves as a playground for exploring data and building charts. Once a dashboard is ready, it can be published to Apache Superset with a single click:

1. **Virtual Dataset Creation** — Each chart's `executed_sql` is wrapped as a Superset virtual dataset via the REST API. Virtual datasets are SQL-based (not physical tables), so BigQuery remains the single source of truth.
2. **Chart Generation** — The Vega-Lite spec is converted to Superset's chart config format and created via the MCP server's `generate_chart` tool, bound to the virtual dataset.
3. **Dashboard Assembly** — All chart IDs are collected and passed to `generate_dashboard` to create a Superset dashboard.

```
BQ (source of truth)
  └─► Agent SQL query
        └─► Streamlit chart (Vega-Lite)
              └─► Virtual Dataset (SQL → BQ)
                    └─► Superset Chart
                          └─► Superset Dashboard
```

Individual charts can also be exported one at a time via the "Send to Superset" button on each chart card.

## Prerequisites

*   Python 3.11 or higher.
*   A Google Cloud Project with BigQuery and Vertex AI APIs enabled.
*   [uv](https://github.com/astral-sh/uv) package manager (recommended).

## Setup

### 1. Data and Authentication Setup

Run the setup script to create the necessary BigQuery dataset and copy sample tables from the `thelook_ecommerce` public dataset.

```bash
./setup.sh [YOUR_PROJECT_ID]
```

The script will also attempt to create a service account and download a JSON key file (`gendash-agent-sa-key.json`).

**Authentication Fallback:**
If your organization policies prevent creating service account keys, the script will complete with a warning. The agents will automatically fall back to using **Application Default Credentials (ADC)**. In this case, ensure you run:

```bash
gcloud auth application-default login
```

### 2. Install Dependencies

Using `uv`:

```bash
uv sync --dev
```

### 3. Build the BigQuery MCP Server

```bash
cd infra/bigquery-mcp-server
npm install
npm run build
cd ../..
```

This builds the Node.js MCP server that the Python BigQuery client communicates with over stdio.

## Configuration

Configuration is managed in `src/config.py` and can be overridden using environment variables or a `.env` file.

Key configuration options:
*   `PROJECT_ID`: Your GCP Project ID.
*   `DATASET_NAME`: BigQuery dataset name (default: `gendash_dataset`).
*   `SA_KEY_PATH`: Path to the service account key file.
*   `MODEL_NAME`: The Gemini model to use (default: `gemini-2.5-flash`).
*   `MODEL_PROVIDER`: Model provider, set to `google-vertex`.
*   `SUPERSET_MCP_URL`: Superset MCP server URL (default: `http://localhost:5008/mcp`).
*   `SUPERSET_USERNAME` / `SUPERSET_PASSWORD`: Credentials for Superset REST API (default: `admin`/`admin`).

## Running the Application

All commands should be run from the `agents/` directory.

To start the Streamlit UI:

```bash
PYTHONPATH=. uv run streamlit run src/ui/app.py
```

## Running Tests

All commands should be run from the `agents/` directory.

To run the full test suite:

```bash
uv run pytest
```

To run only integration tests (requires GCP credentials and the MCP server built):

```bash
uv run pytest tests/integration/
```

To run only unit tests:

```bash
uv run pytest tests/test_bigquery.py tests/test_report.py tests/test_ui.py tests/test_picker.py tests/test_chase_sql.py
```
