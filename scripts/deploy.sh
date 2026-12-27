#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${PROJECT_ID:?Define PROJECT_ID con el ID de Google Cloud}"
: "${REGION:?Define REGION con la región de Cloud Run}"
: "${SECRET_VERSION:?Define SECRET_VERSION con el número de versión de hobi-nim-keys}"
[[ "$SECRET_VERSION" =~ ^[1-9][0-9]*$ ]] || exit 1
account="hobi-api@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud run deploy hobi-backend \
  --project="$PROJECT_ID" --region="$REGION" --source=. \
  --service-account="$account" --allow-unauthenticated \
  --max-instances=3 --concurrency=20 --timeout=90s \
  --set-env-vars="GOOGLE_CLOUD_PROJECT=$PROJECT_ID,NVIDIA_MODEL=${NVIDIA_MODEL:-nvidia/nemotron-3.5-lightning-30b-a3b}" \
  --set-secrets="NVIDIA_API_KEYS=hobi-nim-keys:$SECRET_VERSION"
