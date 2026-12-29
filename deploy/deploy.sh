#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/job-hunter}"
COMPOSE_FILE="${APP_DIR}/deploy/docker-compose.prod.yml"
IMAGE_TAG="${IMAGE_TAG:-}"
GHCR_IMAGE_PREFIX="${GHCR_IMAGE_PREFIX:-ghcr.io/markoseledets-svg/ai-driven-job-hunter}"
GHCR_USER="${GHCR_USER:-}"

if [[ -z "${IMAGE_TAG}" ]]; then
  echo "ERROR: IMAGE_TAG is required." >&2
  exit 1
fi

if [[ ! "${IMAGE_TAG}" =~ ^[A-Za-z0-9._-]+$ ]]; then
  echo "ERROR: IMAGE_TAG contains invalid characters." >&2
  exit 1
fi

if [[ ! -f "${COMPOSE_FILE}" ]]; then
  echo "ERROR: Compose file not found at ${COMPOSE_FILE}." >&2
  exit 1
fi

if [[ ! -s "${APP_DIR}/.env" ]]; then
  echo "ERROR: Environment file ${APP_DIR}/.env is missing or empty." >&2
  exit 1
fi

# Docker Compose v2 interpolates unquoted '$' inside .env files, corrupting Argon2id hashes.
if grep -Eq '^ADMIN_USER_PASSWORD_HASH=\$argon2id' "${APP_DIR}/.env"; then
  echo "ERROR: ADMIN_USER_PASSWORD_HASH in .env must be wrapped in single quotes ('...')." >&2
  exit 1
fi

if [[ -n "${GHCR_USER}" ]]; then
  trap 'docker logout ghcr.io >/dev/null 2>&1 || true' EXIT
  docker login ghcr.io -u "${GHCR_USER}" --password-stdin >/dev/null
fi

export IMAGE_TAG GHCR_IMAGE_PREFIX

echo "[1/5] Pulling images (tag=${IMAGE_TAG})..."
docker compose --project-directory "${APP_DIR}" -f "${COMPOSE_FILE}" pull

echo "[2/5] Starting fluent-bit..."
docker compose --project-directory "${APP_DIR}" -f "${COMPOSE_FILE}" up -d fluent-bit

echo "[3/5] Running database migrations..."
docker compose --project-directory "${APP_DIR}" -f "${COMPOSE_FILE}" run --rm --no-deps web alembic upgrade head

echo "[4/5] Starting updated stack..."
docker compose --project-directory "${APP_DIR}" -f "${COMPOSE_FILE}" up -d --remove-orphans

echo "[5/5] Waiting for web, mcp, and caddy healthcheck..."
healthy=false
web_status="missing"
mcp_status="missing"
caddy_running="false"
for _ in $(seq 1 30); do
  web_status="$(docker inspect --format '{{.State.Health.Status}}' job-hunter-web 2>/dev/null || echo "missing")"
  mcp_status="$(docker inspect --format '{{.State.Health.Status}}' job-hunter-mcp 2>/dev/null || echo "missing")"
  caddy_running="$(docker inspect --format '{{.State.Running}}' job-hunter-caddy 2>/dev/null || echo "false")"
  if [[ "${web_status}" == "healthy" && "${mcp_status}" == "healthy" && "${caddy_running}" == "true" ]]; then
    if docker exec job-hunter-web python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" >/dev/null 2>&1 \
      && docker exec job-hunter-mcp python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=3)" >/dev/null 2>&1; then
      healthy=true
      break
    fi
  fi
  sleep 2
done

if [[ "${healthy}" != "true" ]]; then
  echo "ERROR: Healthcheck failed after waiting 60s (web_status=${web_status}, mcp_status=${mcp_status}, caddy_running=${caddy_running}). Recent logs:" >&2
  docker compose --project-directory "${APP_DIR}" -f "${COMPOSE_FILE}" logs --tail=50 web mcp caddy >&2 || true
  exit 1
fi

docker image prune -f >/dev/null 2>&1 || true
echo "Deploy succeeded (tag=${IMAGE_TAG})."
