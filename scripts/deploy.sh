#!/usr/bin/env bash
set -euo pipefail

# Idempotent EC2 deployment script executed via AWS SSM Run Command.
# Usage: deploy.sh <ecr_registry> <ecr_repo> <image_tag> <aws_region>

ECR_REGISTRY="${1:?ECR registry required}"
ECR_REPO="${2:?ECR repo required}"
IMAGE_TAG="${3:?Image tag required}"
AWS_REGION="${4:-us-east-1}"

CONTAINER_NAME="${CONTAINER_NAME:-shipyard-app}"
ENV_FILE="${ENV_FILE:-/etc/shipyard/app.env}"
STATE_DIR="${STATE_DIR:-/var/lib/shipyard}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8000/health}"
HOST_PORT="${HOST_PORT:-8000}"
CONTAINER_PORT="${CONTAINER_PORT:-8000}"
MAX_HEALTH_RETRIES="${MAX_HEALTH_RETRIES:-15}"
RETRY_DELAY_SECONDS="${RETRY_DELAY_SECONDS:-2}"

mkdir -p "${STATE_DIR}"
IMAGE_URI="${ECR_REGISTRY}/${ECR_REPO}:${IMAGE_TAG}"

echo "[deploy] Logging in to Amazon ECR (${AWS_REGION})..."
aws ecr get-login-password --region "${AWS_REGION}" | \
  docker login --username AWS --password-stdin "${ECR_REGISTRY}"

echo "[deploy] Pulling image ${IMAGE_URI}..."
docker pull "${IMAGE_URI}"

# Record currently running tag before replacing so rollback.sh knows where to return
if [ -f "${STATE_DIR}/current_tag" ]; then
  PREV_TAG="$(cat "${STATE_DIR}/current_tag")"
  if [ -n "${PREV_TAG}" ] && [ "${PREV_TAG}" != "${IMAGE_TAG}" ]; then
    echo "${PREV_TAG}" > "${STATE_DIR}/last_good_tag"
  fi
fi

echo "[deploy] Stopping existing container (if present)..."
docker stop "${CONTAINER_NAME}" >/dev/null 2>&1 || true
docker rm -f "${CONTAINER_NAME}" >/dev/null 2>&1 || true

ENV_ARGS=()
if [ -f "${ENV_FILE}" ]; then
  ENV_ARGS=(--env-file "${ENV_FILE}")
fi

echo "[deploy] Starting container ${CONTAINER_NAME} with tag ${IMAGE_TAG}..."
docker run -d \
  --name "${CONTAINER_NAME}" \
  --restart unless-stopped \
  -p "${HOST_PORT}:${CONTAINER_PORT}" \
  "${ENV_ARGS[@]}" \
  -e "SHIPYARD_IMAGE_TAG=${IMAGE_TAG}" \
  "${IMAGE_URI}"

echo "[deploy] Waiting for health check at ${HEALTH_URL}..."
healthy=0
for attempt in $(seq 1 "${MAX_HEALTH_RETRIES}"); do
  if curl -fsS --max-time 3 "${HEALTH_URL}" >/dev/null 2>&1; then
    healthy=1
    echo "[deploy] Health check passed on attempt ${attempt}."
    break
  fi
  sleep "${RETRY_DELAY_SECONDS}"
done

if [ "${healthy}" -ne 1 ]; then
  echo "[deploy] ERROR: Health check failed after ${MAX_HEALTH_RETRIES} attempts." >&2
  docker logs --tail 50 "${CONTAINER_NAME}" || true
  exit 1
fi

echo "${IMAGE_TAG}" > "${STATE_DIR}/current_tag"

echo "[deploy] Pruning unused Docker images older than 24h..."
docker image prune -af --filter "until=24h" >/dev/null 2>&1 || true

echo "[deploy] Deployment of ${IMAGE_TAG} completed successfully."
