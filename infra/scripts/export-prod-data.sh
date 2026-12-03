#!/usr/bin/env bash
# export-prod-data.sh — RUN THIS ON THE VPS.
#
# Exports ALL current production data (every Postgres DB + the full
# SeaweedFS media bucket) into one timestamped tarball, so it can be
# pulled down and loaded into the local dev stack via the companion
# script import-prod-data.sh (run on the laptop side).
#
# Usage (from the infra/ directory on the VPS):
#   ./scripts/export-prod-data.sh
#
# Output: /root/prod_data_export_<timestamp>.tar.gz
#   db/<dbname>.dump   — one pg_dump -Fc (custom format) per database
#   media/             — full recursive copy of the media bucket's objects
#
# The uncompressed working folder is deleted right after tarring (keeping
# both doubles disk use for nothing), and only the last 3 export
# tarballs are kept — older ones are auto-deleted each run. Without this,
# every run would leave a new multi-hundred-MB file behind forever.
#
# Safe to run anytime against the live stack:
#   - pg_dump takes an internally consistent snapshot; it does not block
#     normal reads/writes on the database.
#   - The SeaweedFS step is a read-only S3 sync (ListObjects + GetObject).
# Neither step touches or restarts any running container.
#
# NOTE on essay_db: in this production stack essay-service's data lives
# in the SAME shared `postgres` container as the other 7 databases (see
# infra/init-db.sql — it creates essay_db + essay_db_user there too).
# There is no separate essay-postgres service in docker-compose.prod*.yml.
# That differs from local dev, where essay_db runs on its own dedicated
# essay-postgres container — import-prod-data.sh accounts for that
# asymmetry on the receiving end.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
INFRA_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$INFRA_DIR" || exit

COMPOSE=(docker compose -f docker-compose.prod.yml -f docker-compose.prod.selfhosted.yml)
BUCKET="spark-app-media-2026"
TIMESTAMP=$(date -u +"%Y%m%dT%H%M%SZ")
EXPORT_DIR="/root/prod_data_export_${TIMESTAMP}"

mkdir -p "${EXPORT_DIR}/db" "${EXPORT_DIR}/media"
echo "Export directory: ${EXPORT_DIR}"

echo ""
echo "=== [1/2] Dumping all databases on the shared postgres container ==="
DBS=$("${COMPOSE[@]}" exec -T postgres \
  psql -U postgres -tAc \
  "SELECT datname FROM pg_database WHERE datistemplate = false AND datname NOT IN ('postgres');" \
  | tr -d '\r')

if [ -z "$DBS" ]; then
  echo "ERROR: discovered zero databases — is the postgres container up?" >&2
  exit 1
fi

for db in $DBS; do
  db_trimmed=$(echo "$db" | xargs)
  [ -z "$db_trimmed" ] && continue
  echo "  -> dumping ${db_trimmed}"
  "${COMPOSE[@]}" exec -T postgres \
    pg_dump -U postgres -Fc "${db_trimmed}" > "${EXPORT_DIR}/db/${db_trimmed}.dump"
  SIZE=$(wc -c < "${EXPORT_DIR}/db/${db_trimmed}.dump" | tr -d ' ')
  echo "     ${db_trimmed}.dump — ${SIZE} bytes"
done

echo ""
echo "=== [2/2] Exporting media bucket (${BUCKET}) from SeaweedFS ==="
"${COMPOSE[@]}" run --rm -T \
  -e AWS_ACCESS_KEY_ID=spark_media_access_key \
  -e AWS_SECRET_ACCESS_KEY=spark_media_secret_key_dev_2024 \
  -e AWS_DEFAULT_REGION=us-east-1 \
  --entrypoint /bin/sh \
  --volume "${EXPORT_DIR}/media:/export_media" \
  seaweedfs-init -c \
  "aws --endpoint-url http://seaweedfs:8333 s3 sync s3://${BUCKET} /export_media"

echo ""
echo "=== Packaging tarball ==="
tar -czf "${EXPORT_DIR}.tar.gz" -C "$(dirname "$EXPORT_DIR")" "$(basename "$EXPORT_DIR")"
du -sh "${EXPORT_DIR}.tar.gz"

# The uncompressed folder is redundant once it's tarred — keeping both
# doubles the disk cost of every single run for no reason.
rm -rf "${EXPORT_DIR}"

# Retention: without this, every run leaves a new tarball on disk forever
# with nothing ever cleaning up the old ones (unlike backup.sh, which
# already has a proper retention policy). Keep only the last 3.
KEEP=3
echo ""
echo "=== Retention: keeping the last ${KEEP} export tarballs ==="
# shellcheck disable=SC2012
ls -1t /root/prod_data_export_*.tar.gz 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r old_file; do
  echo "  -> removing old export: ${old_file}"
  rm -f "${old_file}"
done

echo ""
echo "DONE. Download this single file to your laptop, then run"
echo "import-prod-data.sh against it there:"
echo "  ${EXPORT_DIR}.tar.gz"
