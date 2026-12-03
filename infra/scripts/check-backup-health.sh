#!/usr/bin/env bash
# check-backup-health.sh — quick go/no-go on whether backups are actually
# happening. Run manually anytime, or wire into a monitoring check.
#
# Exit 0 = healthy (ran successfully within the last ~36 hours)
# Exit 1 = unhealthy (failed, missing, or stale) — prints why.

set -uo pipefail

BACKUP_DIR="${BACKUP_DIR:-/backups}"
STATUS_FILE="${BACKUP_DIR}/LAST_RUN_STATUS"
MAX_AGE_HOURS=36

if [ ! -f "$STATUS_FILE" ]; then
  echo "UNHEALTHY: no backup has ever run (${STATUS_FILE} does not exist)."
  exit 1
fi

CONTENTS=$(cat "$STATUS_FILE")
FILE_AGE_SECONDS=$(( $(date +%s) - $(stat -c %Y "$STATUS_FILE" 2>/dev/null || stat -f %m "$STATUS_FILE") ))
FILE_AGE_HOURS=$(( FILE_AGE_SECONDS / 3600 ))

if echo "$CONTENTS" | grep -q "^FAILED"; then
  echo "UNHEALTHY: last backup run reported failure: ${CONTENTS}"
  exit 1
fi

if [ "$FILE_AGE_HOURS" -gt "$MAX_AGE_HOURS" ]; then
  echo "UNHEALTHY: last successful backup was ${FILE_AGE_HOURS}h ago (expected within ${MAX_AGE_HOURS}h) — cron may not be running."
  exit 1
fi

echo "HEALTHY: ${CONTENTS} (${FILE_AGE_HOURS}h ago)"
exit 0
