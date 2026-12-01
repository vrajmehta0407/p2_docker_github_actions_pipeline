#!/usr/bin/env bash
set -euo pipefail

# Idempotent EC2 rollback script. Re-deploys last_good_tag (or explicit tag arg).
# Usage: rollback.sh <ecr_registry> <ecr_repo> <aws_region> [target_tag]

ECR_REGISTRY="${1:?ECR registry required}"
ECR_REPO="${2:?ECR repo required}"
AWS_REGION="${3:-us-east-1}"
EXPLICIT_TAG="${4:-}"

STATE_DIR="${STATE_DIR:-/var/lib/shipyard}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -n "${EXPLICIT_TAG}" ]; then
  TARGET_TAG="${EXPLICIT_TAG}"
elif [ -f "${STATE_DIR}/last_good_tag" ]; then
  TARGET_TAG="$(cat "${STATE_DIR}/last_good_tag")"
else
  echo "[rollback] ERROR: No last_good_tag recorded in ${STATE_DIR} and no explicit tag provided." >&2
  exit 1
fi

if [ -z "${TARGET_TAG}" ]; then
  echo "[rollback] ERROR: Resolved target tag is empty." >&2
  exit 1
fi

echo "[rollback] Rolling back to tag: ${TARGET_TAG}"
exec "${SCRIPT_DIR}/deploy.sh" "${ECR_REGISTRY}" "${ECR_REPO}" "${TARGET_TAG}" "${AWS_REGION}"
