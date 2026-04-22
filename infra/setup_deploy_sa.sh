#!/bin/bash
set -e

PROJECT_ID=$(gcloud config get-value project)
if [ -z "$PROJECT_ID" ]; then
    echo "Error: No active project found."
    exit 1
fi

PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')

SA_NAME="superset-deployer"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

echo "Creating Service Account $SA_NAME..."
gcloud iam service-accounts create "$SA_NAME" \
    --display-name="Superset Deployer" \
    --project="$PROJECT_ID" || echo "Service account may already exist."

echo "Granting Owner role to $SA_EMAIL..."
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:$SA_EMAIL" \
    --role="roles/owner"

CLOUDBUILD_SA="${PROJECT_NUMBER}@cloudbuild.gserviceaccount.com"

echo "Granting Service Account User to Cloud Build SA on $SA_EMAIL..."
gcloud iam service-accounts add-iam-policy-binding "$SA_EMAIL" \
    --member="serviceAccount:$CLOUDBUILD_SA" \
    --role="roles/iam.serviceAccountUser" \
    --project="$PROJECT_ID"

# Also grant permissions to the user running the build to act as the SA
USER_ACCOUNT=$(gcloud config get-value account)
echo "Granting Service Account User to $USER_ACCOUNT on $SA_EMAIL..."
gcloud iam service-accounts add-iam-policy-binding "$SA_EMAIL" \
    --member="user:$USER_ACCOUNT" \
    --role="roles/iam.serviceAccountUser" \
    --project="$PROJECT_ID"

# Address the specific error: grant storage viewer to the compute SA
COMPUTE_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
echo "Granting Storage Object Viewer to $COMPUTE_SA..."
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:$COMPUTE_SA" \
    --role="roles/storage.objectViewer"

echo "Setup complete."
echo "You can now use this Service Account in your gcloud builds submit commands by adding:"
echo "  --service-account=\"projects/$PROJECT_ID/serviceAccounts/$SA_EMAIL\""
