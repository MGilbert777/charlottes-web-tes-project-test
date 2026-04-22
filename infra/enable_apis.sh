#!/bin/bash

# Check if project ID is provided
if [ -z "$1" ]; then
  echo "Usage: $0 <PROJECT_ID>"
  exit 1
fi

PROJECT_ID=$1

echo "Enabling required APIs for project: $PROJECT_ID"

APIS=(
  "compute.googleapis.com"
  "container.googleapis.com"
  "sqladmin.googleapis.com"
  "redis.googleapis.com"
  "artifactregistry.googleapis.com"
  "secretmanager.googleapis.com"
  "cloudbuild.googleapis.com"
  "servicenetworking.googleapis.com"
  "cloudresourcemanager.googleapis.com"
  "iam.googleapis.com"
)

for api in "${APIS[@]}"; do
  echo "Enabling $api..."
  gcloud services enable "$api" --project="$PROJECT_ID"
done

echo "All required APIs enabled."
