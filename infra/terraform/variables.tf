variable "project_id" {
  description = "The GCP Project ID"
  type        = string
}

variable "region" {
  description = "The region for resources"
  type        = string
  default     = "us-central1"
}

variable "vpc_name" {
  description = "The name of the VPC"
  type        = string
  default     = "superset-vpc"
}

variable "subnet_name" {
  description = "The name of the primary subnet"
  type        = string
  default     = "superset-subnet"
}

variable "subnet_cidr" {
  description = "The CIDR range for the primary subnet"
  type        = string
  default     = "10.0.0.0/24"
}

variable "pod_cidr_range" {
  description = "The secondary IP range for Pods"
  type        = string
  default     = "10.1.0.0/16"
}

variable "service_cidr_range" {
  description = "The secondary IP range for Services"
  type        = string
  default     = "10.2.0.0/20"
}

variable "gke_cluster_name" {
  description = "The name of the GKE cluster"
  type        = string
  default     = "superset-cluster"
}

variable "db_instance_name" {
  description = "The name of the Cloud SQL instance"
  type        = string
  default     = "superset-db-v3"
}

variable "db_name" {
  description = "The name of the database"
  type        = string
  default     = "superset"
}

variable "db_user" {
  description = "The database user"
  type        = string
  default     = "superset"
}

variable "redis_instance_name" {
  description = "The name of the Redis instance"
  type        = string
  default     = "superset-redis"
}

variable "gar_repo_name" {
  description = "The name of the Artifact Registry repository"
  type        = string
  default     = "superset-repo"
}

variable "k8s_namespace" {
  description = "The Kubernetes namespace for Superset"
  type        = string
  default     = "superset"
}

variable "ksa_name" {
  description = "The name of the Kubernetes Service Account"
  type        = string
  default     = "superset-ksa"
}

variable "bq_dataset_name" {
  description = "The name of the BigQuery dataset"
  type        = string
  default     = "superset_dataset"
}

# ---------------------------------------------------------------------------
# GenDash Agents
# ---------------------------------------------------------------------------
variable "gendash_namespace" {
  description = "Kubernetes namespace for GenDash agents"
  type        = string
  default     = "gendash"
}

variable "gendash_ksa_name" {
  description = "Kubernetes ServiceAccount name used by the GenDash pod"
  type        = string
  default     = "gendash"
}

variable "gendash_superset_username" {
  description = "Username the GenDash agent uses to authenticate to Superset"
  type        = string
  default     = "admin"
}

variable "gendash_superset_password" {
  description = "Password the GenDash agent uses to authenticate to Superset. Override via TF_VAR_gendash_superset_password or a tfvars file; do not commit real values."
  type        = string
  sensitive   = true
  default     = "admin"
}

# ---------------------------------------------------------------------------
# Identity-Aware Proxy (applied to the GenDash Cloud Run service by the
# Cloud Build pipeline via `gcloud iap web add-iam-policy-binding`).
# ---------------------------------------------------------------------------
variable "iap_allowed_members" {
  description = "IAM members allowed through IAP. Typically a whole org domain, e.g. [\"domain:example.com\"]. Individual users use \"user:alice@example.com\"."
  type        = list(string)
  default     = ["domain:realist.ai"]
}
