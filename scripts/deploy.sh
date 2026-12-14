#!/usr/bin/env bash
# Build the server image and deploy it to Google Cloud Run.
#
# Run from the project root after the one-time setup in docs/deploy.md:
#   scripts/deploy.sh
# The image is tagged with the current commit, so commit before deploying.
set -euo pipefail

PROJECT="${PROJECT:-anac-rbacs}"
REGION="${REGION:-southamerica-east1}"  # São Paulo, next to the Neon database
SERVICE="${SERVICE:-anac-rbacs}"

if [ -n "$(git status --porcelain)" ]; then
  echo "uncommitted changes: commit first, so the image tag names what was deployed" >&2
  exit 1
fi

IMAGE="$REGION-docker.pkg.dev/$PROJECT/anac-rbacs/server:$(git rev-parse --short HEAD)"

# Cloud Run runs amd64; a Mac with Apple silicon builds arm64 unless told otherwise.
docker buildx build --platform linux/amd64 --tag "$IMAGE" --push .

# --min-instances 0: no cost while idle; the first request after a pause starts a container.
# --max-instances 1: caps the bill, and the embedding API's rate limit is per account anyway.
# --service-account: an account that can read the three secrets and nothing else; the default
#   compute account has Editor on the whole project.
# --no-invoker-iam-check: Cloud Run would otherwise try to read "Authorization: Bearer" as a
#   Google identity token and reject requests before they reach the server's own token check.
gcloud run deploy "$SERVICE" \
  --project "$PROJECT" \
  --region "$REGION" \
  --image "$IMAGE" \
  --service-account "anac-rbacs-runtime@$PROJECT.iam.gserviceaccount.com" \
  --port 8000 \
  --memory 512Mi \
  --cpu 1 \
  --min-instances 0 \
  --max-instances 1 \
  --concurrency 20 \
  --timeout 60 \
  --no-invoker-iam-check \
  --set-secrets "ANAC_DATABASE_URL=anac-database-url:latest,VOYAGE_API_KEY=voyage-api-key:latest,ANAC_API_TOKEN=anac-api-token:latest"

echo "MCP endpoint: $(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format 'value(status.url)')/mcp"
