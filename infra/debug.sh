#!/bin/bash
gcloud container clusters get-credentials superset-cluster --region us-central1
echo "=== SUPERSET PODS ===" > output.txt
kubectl get pods -n superset >> output.txt

# Upload to GCS
gsutil cp output.txt gs://superset-492614_cloudbuild/debug-output.txt
