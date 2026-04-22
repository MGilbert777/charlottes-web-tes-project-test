# ---------------------------------------------------------------------------
# GenDash Agents — GCP resources (Cloud Run deployment model)
#
# Creates:
#   * GSA `gendash-agent-sa` with BigQuery + Vertex AI access (runtime SA for
#     both the GenDash and MCP Toolbox Cloud Run services).
#   * Secret Manager entries for Superset agent credentials + tools.yaml.
#   * Required API enablement.
#
# Not created here (done by the Cloud Build pipeline):
#   * The Cloud Run services themselves and their IAP/IAM bindings. Keeping
#     service rollouts in Cloud Build mirrors the existing Superset pattern
#     and avoids TF drift each time the image tag changes.
# ---------------------------------------------------------------------------

resource "google_project_service" "gendash_apis" {
  for_each = toset([
    "aiplatform.googleapis.com",
  ])
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

# ---------------------------------------------------------------------------
# Service Account
# ---------------------------------------------------------------------------
resource "google_service_account" "gendash_sa" {
  account_id   = "gendash-agent-sa"
  display_name = "GenDash Agents Service Account"
}

resource "google_project_iam_member" "gendash_bq_viewer" {
  project = var.project_id
  role    = "roles/bigquery.dataViewer"
  member  = "serviceAccount:${google_service_account.gendash_sa.email}"
}

resource "google_project_iam_member" "gendash_bq_job_user" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${google_service_account.gendash_sa.email}"
}

resource "google_project_iam_member" "gendash_vertex_user" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${google_service_account.gendash_sa.email}"
}

# Workload Identity: KSA `gendash` in ns `gendash` impersonates the GSA.
resource "google_service_account_iam_member" "gendash_workload_identity_user" {
  service_account_id = google_service_account.gendash_sa.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "serviceAccount:${var.project_id}.svc.id.goog[${var.gendash_namespace}/${var.gendash_ksa_name}]"
}

# ---------------------------------------------------------------------------
# Superset agent credentials (consumed by the GenDash Cloud Run service via
# --update-secrets; no CSI driver needed on Cloud Run).
# ---------------------------------------------------------------------------
resource "google_secret_manager_secret" "superset_agent_username" {
  secret_id = "GENDASH_SUPERSET_USERNAME"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
}

resource "google_secret_manager_secret_version" "superset_agent_username_version" {
  secret      = google_secret_manager_secret.superset_agent_username.id
  secret_data = var.gendash_superset_username
}

resource "google_secret_manager_secret" "superset_agent_password" {
  secret_id = "GENDASH_SUPERSET_PASSWORD"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
}

resource "google_secret_manager_secret_version" "superset_agent_password_version" {
  secret      = google_secret_manager_secret.superset_agent_password.id
  secret_data = var.gendash_superset_password
}

resource "google_secret_manager_secret_iam_member" "gendash_superset_username_accessor" {
  secret_id = google_secret_manager_secret.superset_agent_username.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.gendash_sa.email}"
}

resource "google_secret_manager_secret_iam_member" "gendash_superset_password_accessor" {
  secret_id = google_secret_manager_secret.superset_agent_password.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.gendash_sa.email}"
}

# ---------------------------------------------------------------------------
# MCP Toolbox tools.yaml stored as a Secret Manager entry so it can be mounted
# into the Toolbox Cloud Run service as a file (no image rebuild on config
# changes, no ConfigMap resource).
# ---------------------------------------------------------------------------
resource "google_secret_manager_secret" "toolbox_tools_yaml" {
  secret_id = "GENDASH_TOOLBOX_TOOLS_YAML"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
}

resource "google_secret_manager_secret_version" "toolbox_tools_yaml_version" {
  secret = google_secret_manager_secret.toolbox_tools_yaml.id
  secret_data = <<-EOT
    sources:
      bigquery:
        kind: bigquery
        project: ${var.project_id}

    tools:
      execute_sql:
        kind: bigquery-execute-sql
        source: bigquery
        description: Execute a read-only BigQuery SQL query and return rows.

    toolsets:
      gendash:
        - execute_sql
  EOT
}

resource "google_secret_manager_secret_iam_member" "toolbox_tools_yaml_accessor" {
  secret_id = google_secret_manager_secret.toolbox_tools_yaml.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.gendash_sa.email}"
}
