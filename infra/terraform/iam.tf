# Google Service Account for Superset
resource "google_service_account" "superset_sa" {
  account_id   = "superset-app-sa"
  display_name = "Superset Application Service Account"
}

# BigQuery Permissions
resource "google_project_iam_member" "bq_viewer" {
  project = var.project_id
  role    = "roles/bigquery.dataViewer"
  member  = "serviceAccount:${google_service_account.superset_sa.email}"
}

resource "google_project_iam_member" "bq_job_user" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${google_service_account.superset_sa.email}"
}

# Random Passwords
resource "random_password" "superset_secret_key" {
  length  = 32
  special = true
}

resource "random_password" "db_password" {
  length  = 16
  special = false # Avoid special chars in DB password to prevent URL encoding issues
}

resource "random_password" "redis_password" {
  length  = 16
  special = false
}

# Secret Manager Secrets
resource "google_secret_manager_secret" "superset_secret_key" {
  secret_id = "SUPERSET_SECRET_KEY"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
}

resource "google_secret_manager_secret_version" "superset_secret_key_version" {
  secret      = google_secret_manager_secret.superset_secret_key.id
  secret_data = random_password.superset_secret_key.result
}

resource "google_secret_manager_secret" "db_password" {
  secret_id = "SUPERSET_DB_PASSWORD"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
}

resource "google_secret_manager_secret_version" "db_password_version" {
  secret      = google_secret_manager_secret.db_password.id
  secret_data = random_password.db_password.result
}

resource "google_secret_manager_secret" "redis_password" {
  secret_id = "SUPERSET_REDIS_PASSWORD"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
}

resource "google_secret_manager_secret_version" "redis_password_version" {
  secret      = google_secret_manager_secret.redis_password.id
  secret_data = random_password.redis_password.result
}

# Grant Secret Manager Access to GSA
resource "google_secret_manager_secret_iam_member" "superset_secret_key_accessor" {
  secret_id = google_secret_manager_secret.superset_secret_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.superset_sa.email}"
}

resource "google_secret_manager_secret_iam_member" "db_password_accessor" {
  secret_id = google_secret_manager_secret.db_password.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.superset_sa.email}"
}

resource "google_secret_manager_secret_iam_member" "redis_password_accessor" {
  secret_id = google_secret_manager_secret.redis_password.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.superset_sa.email}"
}
