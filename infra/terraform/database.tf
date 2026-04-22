# Cloud SQL for PostgreSQL
resource "google_sql_database_instance" "postgres" {
  name             = var.db_instance_name
  database_version = "POSTGRES_15"
  region           = var.region

  depends_on = [google_service_networking_connection.private_vpc_connection]

  settings {
    tier = "db-g1-small" # Smallest tier for testing, adjust as needed

    ip_configuration {
      ipv4_enabled                                  = false
      private_network                               = google_compute_network.vpc.id
      enable_private_path_for_google_cloud_services = true
    }
  }
}

resource "google_sql_database" "superset_db" {
  name     = var.db_name
  instance = google_sql_database_instance.postgres.name
}

resource "google_sql_user" "superset_user" {
  name     = var.db_user
  instance = google_sql_database_instance.postgres.name
  password = random_password.db_password.result
}

# Cloud Memorystore (Redis)
resource "google_redis_instance" "redis" {
  name           = var.redis_instance_name
  tier           = "BASIC"
  memory_size_gb = 1

  region                  = var.region
  authorized_network      = google_compute_network.vpc.id
  connect_mode            = "DIRECT_PEERING"
  redis_version           = "REDIS_6_X"
  auth_enabled            = true
  transit_encryption_mode = "DISABLED" # Adjust if encryption is needed
}
