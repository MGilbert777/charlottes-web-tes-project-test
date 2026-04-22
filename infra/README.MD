# Apache Superset on GKE with BigQuery Support

This repository contains the Infrastructure as Code (IaC) and deployment pipelines for setting up Apache Superset on Google Kubernetes Engine (GKE) Autopilot. It is configured to use Cloud SQL (Postgres) for metadata, Cloud Memorystore (Redis) for caching, and connects to BigQuery. Secrets are managed securely using GCP Secret Manager and mounted into the pods using the Secret Manager CSI Driver.

## Project Structure

- **`docker/`**: Contains the `Dockerfile` that extends the official Apache Superset image to include BigQuery drivers.
- **`helm/`**: Contains `values.yaml` for configuring the Superset Helm chart.
- **`pipelines/`**: Contains Cloud Build YAML files for infrastructure and application deployment.
- **`terraform/`**: Contains Terraform configurations for provisioning all Google Cloud resources.

---

## Requirements

Before you begin, ensure you have the following:

1.  **Google Cloud Project**: A project with billing enabled.
2.  **Google Cloud SDK**: Installed and authenticated (`gcloud auth login`).
3.  **Required APIs**: The following APIs must be enabled in your project:
    -   Compute Engine API (`compute.googleapis.com`)
    -   Kubernetes Engine API (`container.googleapis.com`)
    -   Cloud SQL Admin API (`sqladmin.googleapis.com`)
    -   Cloud Memorystore for Redis API (`redis.googleapis.com`)
    -   Artifact Registry API (`artifactregistry.googleapis.com`)
    -   Secret Manager API (`secretmanager.googleapis.com`)
    -   Cloud Build API (`cloudbuild.googleapis.com`)

    *Alternatively, you can use the provided script to enable these APIs:*
    ```bash
    ./enable_apis.sh YOUR_PROJECT_ID
    ```
4.  **Terraform State Bucket**: A GCS bucket to store the Terraform state file.
5.  **Permissions**: The user or service account running the deployment must have sufficient permissions to create the resources listed above (e.g., `roles/owner` or a combination of specific resource admin roles).

---

## Automated Deployment (Recommended)

If you want to automate the entire process, you can use the `deploy.sh` script. This script will:
1. Enable all required APIs.
2. Create a GCS bucket for Terraform state (if it doesn't exist).
3. Run the Infrastructure Provisioning pipeline.
4. Run the Application Deployment pipeline.

To use it, simply run:
```bash
./deploy.sh [YOUR_PROJECT_ID] [YOUR_STATE_BUCKET_NAME] [REGION]
```
If you omit the arguments, it will try to use the current active gcloud project and generate a bucket name based on it.

---

## Step-by-Step Implementation Guide

The deployment is split into two phases: Infrastructure Provisioning and Application Deployment. Both are driven by Cloud Build pipelines.

### Phase 1: Infrastructure Provisioning

This phase uses Terraform to create the network, GKE cluster, database, cache, and IAM bindings.

1.  **Create a GCS Bucket for Terraform State** (if you don't have one):
    ```bash
    gsutil mb -l us-central1 gs://YOUR_STATE_BUCKET_NAME
    ```

2.  **Update the Pipeline Configuration**:
    Open `pipelines/infra-pipeline.yaml` and update the `_STATE_BUCKET` substitution default value, or plan to pass it via command line.

3.  **Run the Infrastructure Pipeline**:
    Execute the following command to trigger Cloud Build:
    ```bash
    gcloud builds submit --config pipelines/infra-pipeline.yaml \
      --substitutions=_STATE_BUCKET=YOUR_STATE_BUCKET_NAME
    ```
    *Note: You can also override `_REGION` if needed.*

    This step will:
    -   Provision a VPC and subnets.
    -   Create a GKE Autopilot cluster with the Secret Manager CSI driver enabled.
    -   Create a Cloud SQL for PostgreSQL instance.
    -   Create a Cloud Memorystore for Redis instance.
    -   Create an Artifact Registry repository.
    -   Generate secure random passwords and store them in Secret Manager.
    -   Configure IAM roles and Workload Identity.

### Phase 2: Application Deployment

This phase builds the custom Superset image, pushes it to Artifact Registry, and deploys Superset via Helm.

1.  **Run the Deployment Pipeline**:
    Execute the following command to trigger Cloud Build:
    ```bash
    gcloud builds submit --config pipelines/deploy-pipeline.yaml \
      --substitutions=_STATE_BUCKET=YOUR_STATE_BUCKET_NAME,_GKE_CLUSTER_NAME=superset-cluster
    ```
    *Ensure `_GKE_CLUSTER_NAME` matches the name used in your Terraform configuration (default is `superset-cluster`).*

    This step will:
    -   Read outputs from the Terraform state (IPs, repository URLs).
    -   Build the Docker image in `docker/` containing the BigQuery driver.
    -   Push the image to Artifact Registry.
    -   Inject the correct IPs and image URLs into `helm/values.yaml`.
    -   Connect to the GKE cluster.
    -   Create the `superset` namespace and the `SecretProviderClass` for Secret Manager.
    -   Deploy Apache Superset using the official Helm chart with the prepared `values.yaml`.

---

## Accessing Superset

Once the deployment pipeline completes successfully:

1.  **Get Credentials**: Get access to your GKE cluster.
    ```bash
    gcloud container clusters get-credentials superset-cluster --region us-central1
    ```

2.  **Port Forward**: To access the UI locally, you can use port forwarding:
    ```bash
    kubectl port-forward svc/superset 8088:8088 -n superset
    ```
    Then open `http://localhost:8088` in your browser.

3.  **Login**: Check the official Superset chart documentation for the default admin credentials or check if the init job creates one. (Typically you might need to run `superset fab create-admin` if not automated by the chart).