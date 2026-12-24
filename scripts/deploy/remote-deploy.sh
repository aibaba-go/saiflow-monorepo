#!/usr/bin/env bash
# Runs on the VPS as `deploy` (called over SSH by the Deploy workflow):
#   printf '%s\n%s\n' "$GHCR_USER" "$GHCR_TOKEN" | remote-deploy.sh <image_tag>
# Logs in to GHCR with the short-lived token, pulls, migrates, restarts, and always
# logs out again so no registry credential stays on the server (AC-FR-PLAT-005-05).
set -euo pipefail

tag="${1:?usage: remote-deploy.sh <image_tag>  (GHCR user and token on stdin)}"
export DEPLOY_DIR="${DEPLOY_DIR:-/opt/saiflow}"
cd "$DEPLOY_DIR"

# Checked before anything changes: migrations need the migration account (harden-identity).
bash "$DEPLOY_DIR/db-roles.sh" --check
# Which Compose files this server loads (DB_BIND_IP publishes PostgreSQL on the intranet
# only, ADR-012); a bad value stops here, before anything changes.
# shellcheck source=scripts/deploy/compose-files.sh
source "$DEPLOY_DIR/compose-files.sh"
compose_args || exit 2

telemetry=""
monitor_dir="${MONITOR_DIR:-/opt/saiflow-monitor}"
if [[ "$tag" == *-test ]] && [ -f "$monitor_dir/business-telemetry.yaml" ]; then
  telemetry="$monitor_dir/business-telemetry.yaml"
  test -f "$DEPLOY_DIR/Dockerfile.autoinstrument"
  test -f "$DEPLOY_DIR/requirements-autoinstrument.txt"
fi

IFS= read -r ghcr_user
IFS= read -r ghcr_token
if [ -z "$ghcr_user" ] || [ -z "$ghcr_token" ]; then
  echo "remote-deploy: GHCR user/token missing on stdin" >&2
  exit 2
fi

trap 'docker logout ghcr.io >/dev/null 2>&1 || true' EXIT
printf '%s' "$ghcr_token" | docker login ghcr.io -u "$ghcr_user" --password-stdin >/dev/null
unset ghcr_token

# Record the deployed tag in .env (compose reads IMAGE_TAG from it; rollback = old tag,
# kept as PREVIOUS_IMAGE_TAG so the images to go back to are known).
previous="$(sed -n 's/^IMAGE_TAG=//p' .env | tail -n1)"
tmp="$(mktemp "$DEPLOY_DIR/.env.XXXXXX")"
grep -v -e '^IMAGE_TAG=' -e '^PREVIOUS_IMAGE_TAG=' -e '^COMPOSE_FILE=' .env >"$tmp" || true
if [ -n "$previous" ] && [ "$previous" != "$tag" ]; then
  echo "PREVIOUS_IMAGE_TAG=$previous" >>"$tmp"
else
  # same tag again: the tag to go back to stays what it was
  grep '^PREVIOUS_IMAGE_TAG=' .env | tail -n1 >>"$tmp" || true
fi
echo "IMAGE_TAG=$tag" >>"$tmp"
# Manual `docker compose` commands in $DEPLOY_DIR (docs/deployment/README.md) read
# COMPOSE_FILE from .env and so load the same overrides as this deploy (ADR-012).
compose_file="$(compose_file_value)"
[ "$compose_file" = "compose.yaml" ] || echo "COMPOSE_FILE=$compose_file" >>"$tmp"
chmod 600 "$tmp"
mv "$tmp" .env

compose=(docker compose "${COMPOSE_ARGS[@]}")
echo "remote-deploy: pulling $tag"
"${compose[@]}" pull
if [ -n "$telemetry" ]; then
  registry="$(env_value IMAGE_REGISTRY)"
  registry="${registry:-ghcr.io/aibaba-go}"
  instrumented_image="saiflow-be-auto:$tag"
  build_dir="$(mktemp -d "$DEPLOY_DIR/.otel-build.XXXXXX")"
  cp "$DEPLOY_DIR/Dockerfile.autoinstrument" "$DEPLOY_DIR/requirements-autoinstrument.txt" "$build_dir/"
  if ! docker build -f "$build_dir/Dockerfile.autoinstrument" \
    --build-arg "BUSINESS_IMAGE=$registry/saiflow-be-api:$tag" \
    -t "$instrumented_image" "$build_dir"; then
    rm -rf "$build_dir"
    exit 1
  fi
  rm -rf "$build_dir"
  previous_instrumented_image="$(env_value OTEL_BUSINESS_IMAGE)"
  export OTEL_BUSINESS_IMAGE="$instrumented_image"
  COMPOSE_ARGS+=(-f "$telemetry")
  compose=(docker compose "${COMPOSE_ARGS[@]}")
  tmp="$(mktemp "$DEPLOY_DIR/.env.XXXXXX")"
  grep -v -e '^OTEL_BUSINESS_IMAGE=' -e '^COMPOSE_FILE=' .env >"$tmp"
  if [ -n "$previous_instrumented_image" ] && [ "$previous_instrumented_image" != "$instrumented_image" ]; then
    sed -i '/^PREVIOUS_OTEL_BUSINESS_IMAGE=/d' "$tmp"
    echo "PREVIOUS_OTEL_BUSINESS_IMAGE=$previous_instrumented_image" >>"$tmp"
  fi
  echo "OTEL_BUSINESS_IMAGE=$instrumented_image" >>"$tmp"
  echo "COMPOSE_FILE=$(compose_file_value)" >>"$tmp"
  chmod 600 "$tmp"
  mv "$tmp" .env
fi
# The secrets folder and the backend's GCS key must belong to the image's user (ocr-scan-flow).
bash "$DEPLOY_DIR/secrets-perms.sh"
"${compose[@]}" up -d --wait postgres
bash "$DEPLOY_DIR/db-roles.sh"
# A fresh dump (local + GCS, FR-PLAT-006) before any migration; no backup, no migration.
echo "remote-deploy: backing up the database before migrating"
bash "$DEPLOY_DIR/backup.sh"
echo "remote-deploy: migrating"
"${compose[@]}" run --rm saiflow-be-migrate alembic upgrade head
"${compose[@]}" up -d --remove-orphans
# PostgreSQL is published exactly where .env says, or not at all (AC-FR-PLAT-005-06/07).
check_db_published
# The Caddyfile is bind-mounted and not watched: reload so edits take effect.
"${compose[@]}" exec -T caddy caddy reload --config /etc/caddy/Caddyfile
docker image prune -f >/dev/null
echo "remote-deploy: done ($tag)"
