# GKE Autopilot Cluster
resource "google_container_cluster" "primary" {
  provider = google-beta
  name     = var.gke_cluster_name
  location = var.region

  # Enable Autopilot
  enable_autopilot = true

  secret_manager_config {
    enabled = true
  }

  network    = google_compute_network.vpc.id
  subnetwork = google_compute_subnetwork.subnet.id

  # Configure secondary ranges for Pods and Services
  ip_allocation_policy {
    cluster_secondary_range_name  = "pods"
    services_secondary_range_name = "services"
  }

  # Make it a private cluster
  private_cluster_config {
    enable_private_nodes    = true
    enable_private_endpoint = false # Keep endpoint public for easier access, but nodes private. Adjust if needed.
    master_ipv4_cidr_block  = "172.16.0.0/28"
  }

  # Workload Identity is enabled by default in Autopilot
}

# Workload Identity Binding
resource "google_service_account_iam_member" "workload_identity_user" {
  service_account_id = google_service_account.superset_sa.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "serviceAccount:${var.project_id}.svc.id.goog[${var.k8s_namespace}/${var.ksa_name}]"
}
