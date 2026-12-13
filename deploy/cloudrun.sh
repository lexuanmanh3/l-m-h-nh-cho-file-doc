#!/usr/bin/env bash
# Run from the repository root in Google Cloud Shell. No API keys in arguments.
set -euo pipefail
PROJECT_INPUT="${1:-}"
REGION="${2:-asia-southeast1}"
ADMIN_EMAIL="${3:-}"
if [[ -z "$PROJECT_INPUT" ]]; then read -rp "Google Cloud Project ID hoặc Project Number: " PROJECT_INPUT; fi
if [[ -z "$ADMIN_EMAIL" ]]; then read -rp "Email Google được truy cập dashboard: " ADMIN_EMAIL; fi
[[ "$PROJECT_INPUT" =~ ^[a-z0-9-]+$ ]] || { echo "Project không hợp lệ"; exit 1; }
[[ "$ADMIN_EMAIL" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+$ ]] || { echo "Email không hợp lệ"; exit 1; }
PROJECT_ID=$(gcloud projects describe "$PROJECT_INPUT" --format='value(projectId)')
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')
gcloud config set project "$PROJECT_ID"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  firestore.googleapis.com storage.googleapis.com cloudtasks.googleapis.com secretmanager.googleapis.com \
  sheets.googleapis.com docs.googleapis.com drive.googleapis.com iap.googleapis.com \
  cloudscheduler.googleapis.com iamcredentials.googleapis.com
WEB=image-dashboard
WORKER=image-worker
QUEUE=image-generation
BUCKET="${PROJECT_ID}-image-artifacts"
WEB_SA="image-web@${PROJECT_ID}.iam.gserviceaccount.com"
WORKER_SA="image-worker@${PROJECT_ID}.iam.gserviceaccount.com"
TASK_SA="image-tasks@${PROJECT_ID}.iam.gserviceaccount.com"
for NAME in image-web image-worker image-tasks; do
  gcloud iam service-accounts describe "$NAME@$PROJECT_ID.iam.gserviceaccount.com" >/dev/null 2>&1 || \
    gcloud iam service-accounts create "$NAME" --display-name="AI Image Automation $NAME"
done
for ACCOUNT in "$WEB_SA" "$WORKER_SA"; do
  for ROLE in roles/datastore.user roles/cloudtasks.enqueuer; do
    gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$ACCOUNT" --role="$ROLE" --condition=None --quiet >/dev/null
  done
  gcloud iam service-accounts add-iam-policy-binding "$TASK_SA" --member="serviceAccount:$ACCOUNT" --role=roles/iam.serviceAccountUser --quiet >/dev/null
done
gcloud firestore databases describe --database='(default)' >/dev/null 2>&1 || \
  gcloud firestore databases create --database='(default)' --location="$REGION" --type=firestore-native
gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 || \
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update "gs://$BUCKET" --versioning
for ACCOUNT in "$WEB_SA" "$WORKER_SA"; do
  gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$ACCOUNT" --role=roles/storage.objectViewer >/dev/null
done
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$WORKER_SA" --role=roles/storage.objectCreator >/dev/null
for SECRET in ai-image-google-oauth ai-image-openai ai-image-canva; do
  gcloud secrets describe "$SECRET" >/dev/null 2>&1 || gcloud secrets create "$SECRET" --replication-policy=automatic
  for ACCOUNT in "$WEB_SA" "$WORKER_SA"; do
    for ROLE in roles/secretmanager.secretAccessor roles/secretmanager.secretVersionAdder; do
      gcloud secrets add-iam-policy-binding "$SECRET" --member="serviceAccount:$ACCOUNT" --role="$ROLE" --quiet >/dev/null
    done
  done
done
gcloud tasks queues describe "$QUEUE" --location="$REGION" >/dev/null 2>&1 || \
  gcloud tasks queues create "$QUEUE" --location="$REGION"
gcloud tasks queues update "$QUEUE" --location="$REGION" --max-concurrent-dispatches=2 \
  --max-dispatches-per-second=1 --max-attempts=8 --min-backoff=30s --max-backoff=600s --max-retry-duration=86400s
gcloud artifacts repositories describe image-automation --location="$REGION" >/dev/null 2>&1 || \
  gcloud artifacts repositories create image-automation --repository-format=docker --location="$REGION"
IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/image-automation/app:$(date -u +%Y%m%d%H%M%S)"
gcloud builds submit --tag "$IMAGE" .
COMMON="APP_ENV=production,GOOGLE_CLOUD_PROJECT=$PROJECT_ID,REGION=$REGION,STORAGE_BUCKET=$BUCKET,TASKS_QUEUE=$QUEUE,TASKS_SERVICE_ACCOUNT=$TASK_SA"
gcloud run deploy "$WORKER" --image="$IMAGE" --region="$REGION" --service-account="$WORKER_SA" \
  --no-allow-unauthenticated --no-iap --timeout=1300 --concurrency=2 --max-instances=2 --memory=1Gi --cpu=1 \
  --set-env-vars="$COMMON,SERVICE_ROLE=worker,WORKER_URL=https://bootstrap.invalid"
WORKER_URL=$(gcloud run services describe "$WORKER" --region="$REGION" --format='value(status.url)')
gcloud run services update "$WORKER" --region="$REGION" --update-env-vars="WORKER_URL=$WORKER_URL"
gcloud run services add-iam-policy-binding "$WORKER" --region="$REGION" \
  --member="serviceAccount:$TASK_SA" --role=roles/run.invoker --quiet >/dev/null
IAP_AUDIENCE="/projects/$PROJECT_NUMBER/locations/$REGION/services/$WEB"
gcloud run deploy "$WEB" --image="$IMAGE" --region="$REGION" --service-account="$WEB_SA" \
  --no-allow-unauthenticated --iap --timeout=300 --concurrency=10 --max-instances=2 --memory=512Mi \
  --set-env-vars="$COMMON,SERVICE_ROLE=web,WORKER_URL=$WORKER_URL,IAP_AUDIENCE=$IAP_AUDIENCE,ALLOWED_EMAILS=$ADMIN_EMAIL"
gcloud beta services identity create --service=iap.googleapis.com --project="$PROJECT_ID"
gcloud run services add-iam-policy-binding "$WEB" --region="$REGION" \
  --member="serviceAccount:service-$PROJECT_NUMBER@gcp-sa-iap.iam.gserviceaccount.com" --role=roles/run.invoker --quiet >/dev/null
gcloud iap web add-iam-policy-binding --member="user:$ADMIN_EMAIL" --role=roles/iap.httpsResourceAccessor \
  --region="$REGION" --resource-type=cloud-run --service="$WEB" --quiet >/dev/null
# Worker tick discovers new articles only when enabled, and always recovers pending outbox tasks.
SCHEDULER_ARGS=(--location="$REGION" --schedule='*/5 * * * *' --time-zone=Asia/Bangkok \
  --uri="$WORKER_URL/worker/dispatch" --http-method=POST --oidc-service-account-email="$TASK_SA" \
  --oidc-token-audience="$WORKER_URL" --message-body='{}')
if gcloud scheduler jobs describe image-outbox --location="$REGION" >/dev/null 2>&1; then
  gcloud scheduler jobs update http image-outbox "${SCHEDULER_ARGS[@]}"
else
  gcloud scheduler jobs create http image-outbox "${SCHEDULER_ARGS[@]}"
fi
gcloud run services describe "$WEB" --region="$REGION" --format='value(status.url)'
echo "Đã gửi triển khai. Cần mở dashboard, nhập secret và kiểm thử API thật trước khi dùng production."
