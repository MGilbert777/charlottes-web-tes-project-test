output "gke_cluster_name" {
  value = google_container_cluster.primary.name
}

output "gke_cluster_endpoint" {
  value = google_container_cluster.primary.endpoint
}

output "db_instance_ip" {
  value = google_sql_database_instance.postgres.private_ip_address
}

output "redis_instance_ip" {
  value = google_redis_instance.redis.host
}

output "redis_instance_port" {
  value = google_redis_instance.redis.port
}

output "gar_repo_url" {
  value = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.superset_repo.repository_id}"
}

output "gsa_email" {
  value = google_service_account.superset_sa.email
}

# ---------------------------------------------------------------------------
# GenDash Agents
# ---------------------------------------------------------------------------
output "gendash_gsa_email" {
  value = google_service_account.gendash_sa.email
}

output "iap_allowed_members" {
  value = var.iap_allowed_members
}
