resource "google_artifact_registry_repository" "superset_repo" {
  location      = var.region
  repository_id = var.gar_repo_name
  description   = "Docker repository for Superset custom image"
  format        = "DOCKER"
}
