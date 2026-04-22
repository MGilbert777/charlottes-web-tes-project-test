# Superset on GCP + GenDash Agents

Turn natural-language questions into BigQuery SQL, charts, and published Superset dashboards — on a production-ready Apache Superset deployment running on GKE.

This repo bundles two complementary pillars:

- **`infra/`** — Infrastructure as Code (Terraform + Helm + Cloud Build) to deploy Apache Superset on GKE Autopilot, backed by Cloud SQL (Postgres), Memorystore (Redis), Artifact Registry, and Secret Manager.
- **`agents/`** — **GenDash**, an AI system (Pydantic-AI + Vertex AI Gemini) that classifies user intent, generates BigQuery SQL, produces Vega-Lite visualizations, and publishes results to Superset as reusable charts and dashboards.

## How it works

```
          ┌──────────────────────────┐
          │  User (natural language) │
          └────────────┬─────────────┘
                       ▼
     ┌─────────────────────────────────────┐
     │         GenDash (Streamlit UI)      │
     │  intent → ChaseSQL → viz → publish  │
     └───┬─────────────────────────┬───────┘
         │                         │
         ▼                         ▼
   ┌───────────────────┐   ┌──────────────────┐
   │  Google MCP       │   │  Superset MCP    │
   │  Toolbox (BQ)     │   │  sidecar (GKE)   │
   └────────┬──────────┘   └────────┬─────────┘
            │                       │
            ▼                       ▼
   ┌───────────────┐       ┌──────────────────┐
   │   BigQuery    │       │ Superset on GKE  │
   │   (data)      │       │ (charts +        │
   └───────────────┘       │  dashboards)     │
                           └──────────────────┘
```

GenDash queries BigQuery via [Google's MCP Toolbox](https://github.com/googleapis/genai-toolbox) and publishes charts to Superset via its MCP sidecar + REST API. Virtual datasets are auto-created in Superset backed by the BigQuery results SQL.

## Repository layout

```
.
├── infra/                        # Superset on GCP
│   ├── terraform/                # GKE, Cloud SQL, Redis, GAR, IAM, network
│   ├── helm/values.yaml          # Superset Helm values (CSI secrets)
│   ├── docker/Dockerfile         # Superset image + BigQuery drivers
│   ├── k8s/gendash/              # GenDash + MCP Toolbox + Superset MCP k8s manifests
│   ├── pipelines/                # Cloud Build pipelines: infra, deploy, gendash
│   ├── deploy.sh                 # One-shot deploy wrapper
│   ├── enable_apis.sh            # Enable required GCP APIs
│   └── README.MD                 # Detailed infra docs
│
└── agents/                       # GenDash application
    ├── src/
    │   ├── agents/               # Intent classifier, ChaseSQL, viz recommender
    │   ├── bigquery/             # BigQuery MCP client
    │   ├── superset/             # Superset MCP + REST client, Vega→Superset mapper
    │   └── ui/app.py             # Streamlit UI
    ├── main.py
    ├── pyproject.toml
    └── README.md                 # Agent internals docs
```

## Prerequisites

- **GCP project** with billing enabled and the following APIs: `compute`, `container`, `sqladmin`, `redis`, `artifactregistry`, `secretmanager`, `cloudbuild`, `aiplatform`, `bigquery`.
- **CLI tools**: `gcloud`, `kubectl`, `helm`, `terraform`, `uv` (Python ≥ 3.10).
- **A GCS bucket** for Terraform state.
- Permissions to create GKE, Cloud SQL, Memorystore, GAR, and IAM resources (`roles/owner` or equivalent).

## Deploy Superset on GCP

From `infra/`, the fastest path is the automated script:

```bash
cd infra
./enable_apis.sh YOUR_PROJECT_ID
./deploy.sh YOUR_PROJECT_ID YOUR_STATE_BUCKET REGION
```

This enables APIs, provisions all GCP resources via Terraform, builds the Superset image (with BigQuery drivers), and installs the Helm chart.

For manual / step-by-step deployment, CI/CD wiring, and architectural details, see **[infra/README.MD](infra/README.MD)**.

## Deploy GenDash to GKE

GenDash, the BigQuery MCP Toolbox, and the Superset MCP sidecar all run in the same cluster as Superset:

```bash
gcloud builds submit \
  --config infra/pipelines/gendash-pipeline.yaml \
  --substitutions=_REGION=us-central1,_STATE_BUCKET=YOUR_TF_STATE_BUCKET,_GKE_CLUSTER_NAME=superset-cluster \
  .
```

The pipeline builds and pushes the GenDash image, applies all k8s manifests in `infra/k8s/gendash/`, and creates the `gendash-superset-creds` secret from Secret Manager.

Access the UI via port-forward:

```bash
kubectl port-forward -n gendash svc/gendash 8501:80
```

Then open http://localhost:8501.

## Verify deployment

After deploying, run this one-liner to check that all pods are healthy across both namespaces:

```bash
kubectl get pods -n superset && echo "---" && kubectl get pods -n gendash
```

Expected output — all pods `Running` / `Completed`:

```
NAME                             READY   STATUS    RESTARTS   AGE
superset-...                     1/1     Running   0          ...
superset-mcp-...                 1/1     Running   0          ...
---
NAME                             READY   STATUS    RESTARTS   AGE
gendash-...                      1/1     Running   0          ...
toolbox-...                      1/1     Running   0          ...
```

To quickly smoke-test each component:

```bash
# GenDash UI (service port is 80 → forward to local 8501)
kubectl port-forward -n gendash svc/gendash 8501:80
# → open http://localhost:8501

# Superset UI
kubectl port-forward -n superset svc/superset 8088:8088
# → open http://localhost:8088

# Superset MCP health
kubectl port-forward -n superset svc/superset-mcp 5008:5008
curl -s http://localhost:5008/mcp  # expect 406 (MCP needs event-stream, not plain GET)

# BigQuery MCP Toolbox health
kubectl port-forward -n gendash svc/toolbox 5000:5000
curl -s http://localhost:5000/api/toolsets | jq .
```

## Viewing logs

```bash
# GenDash (Streamlit UI + agent pipeline)
kubectl logs -n gendash deployment/gendash -f

# BigQuery MCP Toolbox
kubectl logs -n gendash deployment/toolbox -f

# Superset MCP sidecar
kubectl logs -n superset deployment/superset-mcp -f

# Superset webserver
kubectl logs -n superset deployment/superset -f

# Last N lines (no follow)
kubectl logs -n gendash deployment/gendash --tail=100

# Previous container (if pod restarted)
kubectl logs -n gendash deployment/gendash -p
```

## GKE architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│  GKE Autopilot cluster  (superset-cluster)                          │
│                                                                     │
│  ┌─────────────── namespace: superset ───────────────────────────┐  │
│  │                                                               │  │
│  │  ┌─────────────────────┐   ┌─────────────────────────────┐   │  │
│  │  │  superset (Helm)    │   │  superset-mcp               │   │  │
│  │  │  port 8088          │   │  port 5008                  │   │  │
│  │  │                     │   │  (FastMCP + Flask context   │   │  │
│  │  │  - webserver        │   │   middleware)               │   │  │
│  │  │  - worker           │◄──│                             │   │  │
│  │  │  - beat             │   │  ConfigMap: run_mcp.py      │   │  │
│  │  └──────────┬──────────┘   └─────────────────────────────┘   │  │
│  │             │                                                  │  │
│  │     ┌───────┴────────┐                                        │  │
│  │     │  Cloud SQL     │  (Postgres, private IP)                │  │
│  │     │  Memorystore   │  (Redis, private IP)                   │  │
│  │     └────────────────┘                                        │  │
│  └───────────────────────────────────────────────────────────────┘  │
│                                                                     │
│  ┌─────────────── namespace: gendash ────────────────────────────┐  │
│  │                                                               │  │
│  │  ┌─────────────────────┐   ┌─────────────────────────────┐   │  │
│  │  │  gendash            │   │  toolbox                    │   │  │
│  │  │  (Streamlit UI)     │──►│  (Google MCP Toolbox)       │   │  │
│  │  │  port 8501          │   │  port 5000                  │   │  │
│  │  └──────────┬──────────┘   └──────────────┬──────────────┘   │  │
│  │             │                              │                   │  │
│  └─────────────┼──────────────────────────────┼───────────────── ┘  │
│                │                              │                      │
└────────────────┼──────────────────────────────┼──────────────────────┘
                 │                              │
                 ▼ (MCP + REST)                 ▼ (MCP / SQL)
       ┌──────────────────┐           ┌──────────────────┐
       │  superset-mcp    │           │    BigQuery       │
       │  superset :8088  │           │    (GCP-managed)  │
       └──────────────────┘           └──────────────────┘

Secrets:  Secret Manager → CSI driver (superset) / Cloud Build kubectl (gendash)
Identity: Workload Identity — GKE KSA → GSA with BigQuery + SecretManager roles
Images:   Artifact Registry (us-central1-docker.pkg.dev/…)
```

## Run GenDash locally

```bash
cd agents

# 1. Install Python deps
uv sync

# 2. Set required env vars (or create a .env file)
export SUPERSET_MCP_URL=http://localhost:5008/mcp
export SUPERSET_REST_URL=http://localhost:8088
export SUPERSET_USERNAME=admin
export SUPERSET_PASSWORD=admin

# 3. Authenticate with GCP
gcloud auth application-default login

# 4. Launch the Streamlit UI
PYTHONPATH=. uv run streamlit run src/ui/app.py
```

The BigQuery MCP Toolbox must also be running locally (or port-forwarded from GKE):

```bash
kubectl port-forward -n gendash svc/toolbox 5000:5000
```

Configuration lives in `agents/src/config.py` and is fully env-overridable.

## Configuration reference

Placeholders in `infra/helm/values.yaml` that must be replaced (Terraform outputs populate most of these):

| Placeholder | Meaning | Source |
|---|---|---|
| `__PROJECT_ID__` | GCP project ID | your project |
| `__GAR_REPO_URL__` | Artifact Registry image URL for Superset | `terraform output` |
| `__DB_IP__` | Cloud SQL private IP | `terraform output` |
| `__REDIS_IP__` | Memorystore Redis IP | `terraform output` |

Secrets (`db_pass`, `redis_pass`, `secret_key`, Superset credentials) are pulled from Secret Manager — either via the CSI driver (Superset) or injected as k8s Secrets by Cloud Build (GenDash).

## Production notes

- **Replace `SUPERSET_SECRET_KEY`** — the value in `values.yaml` is a bootstrapping placeholder. Store the real key in Secret Manager and mount via CSI.
- **MCP dev auth** — the Superset MCP sidecar ships with `MCP_DEV_USERNAME=admin`. Disable or replace with proper auth before exposing publicly.
- **External Redis/Postgres** — the bundled Bitnami subcharts are disabled (`enabled: false`); the deployment assumes Cloud SQL + Memorystore. Flip these back on only for local testing.
- **Workload Identity** — the Superset KSA is annotated to impersonate a GSA with BigQuery + Secret Manager access; don't bake service-account keys into the image.

## Find unused Python code

To detect unused functions, classes, and variables in the Python agents code:

```bash
cd agents && uv sync --group dev
bash scripts/find_unused_python.sh
```

Or directly: `cd agents && uv run vulture src`

## License

TBD.
