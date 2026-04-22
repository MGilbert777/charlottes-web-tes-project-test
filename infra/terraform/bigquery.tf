resource "google_bigquery_dataset" "superset_dataset" {
  dataset_id                  = var.bq_dataset_name
  friendly_name               = "Superset Dataset"
  description                 = "Dataset for Superset demo"
  location                    = var.region
  project                     = var.project_id

  # Delete contents on destroy for easier cleanup in demo environments
  delete_contents_on_destroy = true
}

output "bq_dataset_id" {
  value = google_bigquery_dataset.superset_dataset.dataset_id
}
