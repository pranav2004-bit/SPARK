#!/usr/bin/env bash
# import-prod-data.sh — RUN THIS ON YOUR LAPTOP, against the local dev stack.
#
# Takes the tarball produced by export-prod-data.sh (run on the VPS) and
# loads real production data into the local docker-compose.dev.yml stack:
# all 8 Postgres databases + the full SeaweedFS media bucket.
#
# Usage (from the infra/ directory, with the local dev stack already up —
# `docker compose -f docker-compose.dev.yml up -d`):
#   ./scripts/import-prod-data.sh /path/to/prod_data_export_<timestamp>.tar.gz
#
# This OVERWRITES whatever is currently in your local dev databases and
# media bucket. Local dev data is throwaway by design (BUG-012) so that's
# normally fine — but it means anything you seeded locally and care about
# will be gone after this runs.
#
# NOTE on essay_db: local dev runs essay_db on its OWN dedicated
# essay-postgres container (separate from the shared `postgres` container
# the other 7 databases live on) — see docker-compose.dev.yml. The
# exported dump has essay_db.dump alongside the rest; this script just
# knows to restore it to the different host.

set -euo pipefail

# Git Bash on Windows (MSYS2) auto-converts Unix-looking path arguments
# (like "/bin/sh") into broken Windows paths before Docker ever sees them,
# which makes `docker compose run --entrypoint /bin/sh ...` fail with an
# "exec: C:/Program ... no such file" error. This has no effect at all on
# Linux/macOS, so it's safe to always set it.
export MSYS_NO_PATHCONV=1

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
INFRA_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$INFRA_DIR" || exit

if [ $# -ne 1 ]; then
  echo "Usage: $0 /path/to/prod_data_export_<timestamp>.tar.gz" >&2
  exit 1
fi

ARCHIVE="$1"
if [ ! -f "$ARCHIVE" ]; then
  echo "ERROR: file not found: $ARCHIVE" >&2
  exit 1
fi

COMPOSE=(docker compose -f docker-compose.dev.yml)
BUCKET="spark-app-media-2026"
# Deliberately a folder INSIDE the repo (not system /tmp via mktemp): on
# Windows, Docker Desktop can only bind-mount paths under directories it
# already has file sharing access to (which the repo's own folder already
# has, since docker-compose.dev.yml mounts other repo-relative paths just
# fine) — a Git Bash mktemp path lives outside that and gets silently
# mounted as empty, which previously caused the media upload step to
# "succeed" while actually transferring zero files.
WORK_DIR="${INFRA_DIR}/.import_tmp_$$"
mkdir -p "$WORK_DIR"
trap 'rm -rf "$WORK_DIR"' EXIT

echo "=== Extracting archive ==="
tar -xzf "$ARCHIVE" -C "$WORK_DIR"
EXTRACTED_DIR=$(find "$WORK_DIR" -maxdepth 1 -mindepth 1 -type d | head -1)
if [ -z "$EXTRACTED_DIR" ]; then
  echo "ERROR: couldn't find the extracted export directory inside the archive" >&2
  exit 1
fi
echo "Extracted to: $EXTRACTED_DIR"

read -r -p "This will OVERWRITE your local dev databases and media bucket. Continue? [y/N] " CONFIRM
if [ "$CONFIRM" != "y" ] && [ "$CONFIRM" != "Y" ]; then
  echo "Aborted."
  exit 1
fi

# db_name:service:db_user:db_password
DB_MAP=(
  "auth_db:postgres:auth_db_user:auth_dev_password_2024"
  "user_db:postgres:user_db_user:user_dev_password_2024"
  "resource_db:postgres:resource_db_user:resource_dev_password_2024"
  "practice_db:postgres:practice_db_user:practice_dev_password_2024"
  "notification_db:postgres:notification_db_user:notification_dev_password_2024"
  "analytics_db:postgres:analytics_db_user:analytics_dev_password_2024"
  "assessment_db:postgres:assessment_db_user:assessment_dev_password_2024"
  "essay_db:essay-postgres:essay_db_user:essay_dev_password_2024"
)

echo ""
echo "=== [1/2] Restoring databases ==="
for entry in "${DB_MAP[@]}"; do
  IFS=':' read -r db service db_user db_pass <<< "$entry"
  DUMP_FILE="${EXTRACTED_DIR}/db/${db}.dump"
  if [ ! -f "$DUMP_FILE" ]; then
    echo "  -> SKIP ${db}: no dump found in archive at ${DUMP_FILE}"
    continue
  fi
  echo "  -> restoring ${db} (service: ${service}, user: ${db_user})"

  "${COMPOSE[@]}" exec -T -e PGPASSWORD="${db_pass}" "${service}" \
    psql -U "${db_user}" -d "${db}" -tAc \
    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '${db}' AND pid <> pg_backend_pid();" \
    >/dev/null 2>&1 || true

  "${COMPOSE[@]}" exec -T -e PGPASSWORD="${db_pass}" "${service}" \
    pg_restore -U "${db_user}" -d "${db}" --clean --if-exists --no-owner --no-acl \
    < "$DUMP_FILE" || echo "     (non-fatal warnings from pg_restore are normal — e.g. 'role does not exist' for --no-owner, 'does not exist, skipping' for --if-exists on a first run)"

  echo "     ${db} restored"
done

echo ""
echo "=== [2/2] Uploading media into local SeaweedFS (${BUCKET}) ==="
if [ -d "${EXTRACTED_DIR}/media" ] && [ "$(ls -A "${EXTRACTED_DIR}/media" 2>/dev/null)" ]; then
  "${COMPOSE[@]}" run --rm -T \
    -e AWS_ACCESS_KEY_ID=spark_media_access_key \
    -e AWS_SECRET_ACCESS_KEY=spark_media_secret_key_dev_2024 \
    -e AWS_DEFAULT_REGION=us-east-1 \
    --entrypoint /bin/sh \
    --volume "${EXTRACTED_DIR}/media:/import_media:ro" \
    seaweedfs-init -c \
    "aws --endpoint-url http://seaweedfs:8333 s3 sync /import_media s3://${BUCKET}"
else
  echo "  -> no media files found in archive, skipping"
fi

echo ""
echo "DONE. Local dev now has a full copy of production data (DBs + media)."
echo "Restart the app services so they pick up any schema/connection-pool changes:"
echo "  docker compose -f docker-compose.dev.yml restart"
