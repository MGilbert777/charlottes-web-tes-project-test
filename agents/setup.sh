#!/bin/bash
set -e

# Color codes for output
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

# Get the directory where this script is located
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )"

# Allow overriding via env vars or arguments
PROJECT_ID=${1:-$(gcloud config get-value project 2>/dev/null)}
DATASET_NAME="gendash_dataset"
SA_NAME="gendash-agent-sa"

if [ -z "$PROJECT_ID" ]; then
    echo -e "${RED}Error: No active gcloud project found.${NC}"
    echo "Please provide Project ID as first argument or set it via 'gcloud config set project'"
    exit 1
fi

SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

echo -e "${GREEN}Using Project ID: $PROJECT_ID${NC}"
echo -e "${GREEN}Using Dataset: $DATASET_NAME${NC}"
echo -e "${GREEN}Using Service Account: $SA_EMAIL${NC}"

# Create BigQuery Dataset
echo -e "${YELLOW}Creating BigQuery dataset: $DATASET_NAME...${NC}"
bq mk --dataset_id="${PROJECT_ID}:${DATASET_NAME}" || echo -e "${YELLOW}Dataset might already exist or failed to create.${NC}"

# Copy tables from public dataset
echo -e "${YELLOW}Copying tables from public dataset...${NC}"
TABLES=("distribution_centers" "events" "inventory_items" "order_items" "orders" "products" "users")
for TABLE in "${TABLES[@]}"; do
    echo -e "${YELLOW}Copying $TABLE...${NC}"
    bq cp -n "bigquery-public-data:thelook_ecommerce.$TABLE" "${PROJECT_ID}:${DATASET_NAME}.$TABLE" || echo -e "${YELLOW}Failed to copy $TABLE or it already exists.${NC}"
done

# Create Service Account
echo -e "${YELLOW}Creating Service Account: $SA_NAME...${NC}"
gcloud iam service-accounts create "$SA_NAME" --display-name="GenDash Agent Service Account" || echo -e "${YELLOW}Service account might already exist or failed to create.${NC}"

# Grant Permissions
echo -e "${YELLOW}Granting BigQuery Data Viewer role...${NC}"
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:$SA_EMAIL" \
    --role="roles/bigquery.dataViewer"

echo -e "${YELLOW}Granting BigQuery Job User role...${NC}"
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:$SA_EMAIL" \
    --role="roles/bigquery.jobUser"

# Create Key
echo -e "${YELLOW}Creating JSON key file...${NC}"
if gcloud iam service-accounts keys create "${SCRIPT_DIR}/gendash-agent-sa-key.json" \
    --iam-account="$SA_EMAIL"; then
    echo -e "${GREEN}Setup completed!${NC}"
    echo -e "${GREEN}Key file saved to: ${SCRIPT_DIR}/gendash-agent-sa-key.json${NC}"
else
    echo -e "${YELLOW}Warning: Failed to create service account key.${NC}"
    echo -e "${YELLOW}This is likely due to an Organization Policy (e.g., constraints/iam.managed.disableServiceAccountKeyCreation).${NC}"
    echo -e "${YELLOW}The agent will fall back to Application Default Credentials (ADC).${NC}"
    echo -e "${YELLOW}Please run 'gcloud auth application-default login' to authenticate your local environment.${NC}"
    echo -e "${GREEN}Setup completed with warnings.${NC}"
fi

