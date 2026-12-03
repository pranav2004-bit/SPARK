#!/usr/bin/env bash
# SPARK database backup script — RUN THIS ON THE VPS (host-level cron, see
# scripts/install-backup-cron.sh for the one-time setup).
#
# Backs up EVERY current database on the shared `postgres` container —
# auto-discovered at runtime, not a hardcoded list — to BACKUP_DIR
# (default: /backups). Writes a JSON manifest with name, size, checksum,
# duration, timestamp. Retention: 30 daily + 12 monthly (first Sunday of
# month). Exit 0 on full success, non-zero if any database fails after 3
# retries.
#
# WHY AUTO-DISCOVERY, NOT A HARDCODED LIST: the previous version of this
# script hardcoded 7 database names and silently excluded essay_db,
# which lives on this same shared postgres container in production (see
# infra/init-db.sql) — meaning essay data was never backed up at all,
# for as long as this script existed, without ever erroring or warning.
# A hardcoded list fails the same way again the next time a database is
# added. Auto-discovery (SELECT datname FROM pg_database ...) means any
# current or future database on this container is covered automatically,
# with no script change needed.
#
# WHY `docker compose exec` INSTEAD OF A DIRECT TCP CONNECTION: the
# previous version connected directly over TCP as each per-service DB
# user, which only works if something on the host already has pg_dump
# installed and a route to the postgres container's port (not published
# to the host in this stack — confirmed via docker-compose.prod*.yml).
# This version shells out to `docker compose exec`, using the postgres
# container's own built-in pg_dump as the postgres superuser — the same
# proven approach already used successfully in export-prod-data.sh. It
# needs nothing installed on the host beyond docker and docker compose,
# which this VPS already has.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
INFRA_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$INFRA_DIR" || exit

COMPOSE=(docker compose -f docker-compose.prod.yml -f docker-compose.prod.selfhosted.yml)
BACKUP_DIR="${BACKUP_DIR:-/backups}"
MAX_RETRIES=3
TIMESTAMP=$(date -u +"%Y%m%dT%H%M%SZ")
IS_FIRST_SUNDAY=false

mkdir -p "${BACKUP_DIR}/daily" "${BACKUP_DIR}/monthly"

if [ "$(date -u +%A)" = "Sunday" ] && [ "$(date -u +%d)" -le 7 ]; then
  IS_FIRST_SUNDAY=true
fi

MANIFEST_ENTRIES=""
OVERALL_SUCCESS=true
MANIFEST_FILE="${BACKUP_DIR}/manifest_${TIMESTAMP}.json"

# ── discover every database on the shared postgres container ────────────────
DBS=$("${COMPOSE[@]}" exec -T postgres \
  psql -U postgres -tAc \
  "SELECT datname FROM pg_database WHERE datistemplate = false AND datname NOT IN ('postgres');" \
  2>/dev/null | tr -d '\r')

if [ -z "$DBS" ]; then
  echo "[backup] FATAL: discovered zero databases — is the postgres container up?" >&2
  echo "FAILED $(date -u +%Y-%m-%dT%H:%M:%SZ) — could not discover any databases" > "${BACKUP_DIR}/LAST_RUN_STATUS"
  exit 1
fi

# ── per-DB backup ─────────────────────────────────────────────────────────────
for db in $DBS; do
  DB=$(echo "$db" | xargs)
  [ -z "$DB" ] && continue
  BACKUP_FILENAME="${DB}_${TIMESTAMP}.dump"
  BACKUP_PATH="${BACKUP_DIR}/daily/${BACKUP_FILENAME}"
  BACKUP_OK=false
  START_TS=$(date +%s)

  echo "[backup] Starting ${DB} ..."

  for attempt in $(seq 1 "${MAX_RETRIES}"); do
    if "${COMPOSE[@]}" exec -T postgres pg_dump -U postgres -Fc "${DB}" > "${BACKUP_PATH}" 2>/dev/null; then
      echo "[backup] ${DB} — attempt ${attempt} succeeded"
      BACKUP_OK=true
      break
    else
      echo "[backup] ${DB} — attempt ${attempt} failed" >&2
      rm -f "${BACKUP_PATH}"
      if [ "${attempt}" -lt "${MAX_RETRIES}" ]; then
        sleep 5
      fi
    fi
  done

  END_TS=$(date +%s)
  DURATION_MS=$(( (END_TS - START_TS) * 1000 ))

  if [ "${BACKUP_OK}" = "true" ] && [ -f "${BACKUP_PATH}" ]; then
    FILE_SIZE=$(wc -c < "${BACKUP_PATH}" | tr -d ' ')
    CHECKSUM=$(sha256sum "${BACKUP_PATH}" 2>/dev/null | awk '{print $1}' || echo "unknown")

    if [ "${IS_FIRST_SUNDAY}" = "true" ]; then
      MONTH_PATH="${BACKUP_DIR}/monthly/${DB}_$(date -u +%Y%m).dump"
      cp "${BACKUP_PATH}" "${MONTH_PATH}"
      echo "[backup] ${DB} — monthly copy: ${MONTH_PATH}"
    fi

    MANIFEST_ENTRIES="${MANIFEST_ENTRIES}{\"name\":\"${BACKUP_FILENAME}\",\"db\":\"${DB}\",\"size\":${FILE_SIZE},\"checksum\":\"${CHECKSUM}\",\"duration_ms\":${DURATION_MS}},"
    echo "[backup] ${DB} done — ${FILE_SIZE} bytes in ${DURATION_MS}ms"
  else
    echo "[backup] ERROR: ${DB} failed after ${MAX_RETRIES} retries" >&2
    OVERALL_SUCCESS=false
    MANIFEST_ENTRIES="${MANIFEST_ENTRIES}{\"name\":\"${BACKUP_FILENAME}\",\"db\":\"${DB}\",\"size\":0,\"checksum\":\"\",\"duration_ms\":${DURATION_MS},\"error\":\"backup_failed\"},"
  fi
done

# ── retention cleanup ─────────────────────────────────────────────────────────
echo "[backup] Running retention cleanup ..."
find "${BACKUP_DIR}/daily"   -name "*.dump" -mtime +30  -delete 2>/dev/null || true
find "${BACKUP_DIR}/monthly" -name "*.dump" -mtime +365 -delete 2>/dev/null || true
# Manifests themselves: same 30-day daily retention, no need to keep forever.
find "${BACKUP_DIR}" -maxdepth 1 -name "manifest_*.json" -mtime +30 -delete 2>/dev/null || true
echo "[backup] Retention cleanup done"

# ── manifest ──────────────────────────────────────────────────────────────────
MANIFEST_ENTRIES="${MANIFEST_ENTRIES%,}"
cat > "${MANIFEST_FILE}" <<EOF
{
  "timestamp": "${TIMESTAMP}",
  "success": ${OVERALL_SUCCESS},
  "databases": [${MANIFEST_ENTRIES}]
}
EOF
echo "[backup] Manifest written to ${MANIFEST_FILE}"

# ── status marker — cheap, always-current way to check "did last night's
#    backup actually work" without reading logs or JSON ──────────────────────
if [ "${OVERALL_SUCCESS}" = "false" ]; then
  echo "FAILED ${TIMESTAMP} — see ${MANIFEST_FILE}" > "${BACKUP_DIR}/LAST_RUN_STATUS"
  echo "[backup] FAILED" >&2
  exit 1
fi

echo "OK ${TIMESTAMP}" > "${BACKUP_DIR}/LAST_RUN_STATUS"
echo "[backup] SUCCESS"
exit 0
