#!/bin/bash
set -e

# Color codes for output
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

# Allow overriding via env vars or arguments
PROJECT_ID=${1:-$(gcloud config get-value project 2>/dev/null)}
BUCKET_NAME=${2:-"${PROJECT_ID}-superset-tfstate"}
REGION=${3:-"us-central1"}

if [ -z "$PROJECT_ID" ]; then
    echo -e "${RED}Error: No active gcloud project found.${NC}"
    echo "Please provide Project ID as first argument or set it via 'gcloud config set project'"
    exit 1
fi

echo -e "${GREEN}Using Project ID: $PROJECT_ID${NC}"
echo -e "${GREEN}Using State Bucket: $BUCKET_NAME${NC}"
echo -e "${GREEN}Using Region: $REGION${NC}"

# Enable APIs
echo -e "${YELLOW}Enabling required APIs...${NC}"
./enable_apis.sh "$PROJECT_ID"

# Create Bucket if it doesn't exist
echo -e "${YELLOW}Checking for Terraform state bucket...${NC}"
if gsutil ls -b "gs://$BUCKET_NAME" >/dev/null 2>&1; then
    echo -e "${GREEN}Bucket gs://$BUCKET_NAME already exists.${NC}"
else
    echo -e "${YELLOW}Creating bucket gs://$BUCKET_NAME...${NC}"
    gsutil mb -l "$REGION" "gs://$BUCKET_NAME"
fi

# Phase 1: Infrastructure Provisioning
echo -e "${YELLOW}Starting Phase 1: Infrastructure Provisioning...${NC}"
gcloud beta builds submit --config pipelines/infra-pipeline.yaml \
  --substitutions=_STATE_BUCKET="$BUCKET_NAME",_REGION="$REGION" \
  --service-account="projects/$PROJECT_ID/serviceAccounts/superset-deployer@$PROJECT_ID.iam.gserviceaccount.com"

# Phase 2: Application Deployment
echo -e "${YELLOW}Starting Phase 2: Application Deployment...${NC}"
gcloud beta builds submit --config pipelines/deploy-pipeline.yaml \
  --substitutions=_STATE_BUCKET="$BUCKET_NAME",_REGION="$REGION" \
  --service-account="projects/$PROJECT_ID/serviceAccounts/superset-deployer@$PROJECT_ID.iam.gserviceaccount.com"

echo -e "${GREEN}Deployment completed successfully!${NC}"
echo -e "${YELLOW}To access Superset:${NC}"
echo "1. Get credentials: gcloud container clusters get-credentials superset-cluster --region $REGION"
echo "2. Port forward: kubectl port-forward svc/superset 8088:8088 -n superset"
echo "3. Open http://localhost:8088 in your browser"
