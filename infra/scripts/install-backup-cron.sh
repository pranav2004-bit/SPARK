#!/usr/bin/env bash
# install-backup-cron.sh — RUN THIS ONCE ON THE VPS to schedule backup.sh.
#
# Installs a root crontab entry that runs backup.sh every day at 02:15 UTC
# (a quiet hour, unlikely to collide with real user traffic), logging its
# output to /var/log/spark-backup.log.
#
# Safe to re-run: checks for an existing entry first and does nothing if
# one is already installed, instead of adding a duplicate.

set -euo pipefail

# Optional: pass an email address as $1 to have cron email that address
# whenever the backup job prints anything or fails (cron's built-in
# MAILTO behavior). This only actually delivers mail if the VPS has a
# working local mail transfer agent (sendmail/postfix/msmtp) already
# configured — if it doesn't, cron will try and silently fail to send,
# so don't rely on this alone. check-backup-health.sh works regardless
# of whether mail delivery works, and is the more dependable check.
ALERT_EMAIL="${1:-}"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKUP_SCRIPT="${SCRIPT_DIR}/backup.sh"
LOG_FILE="/var/log/spark-backup.log"
CRON_MARKER="# spark-db-backup"
CRON_LINE="15 2 * * * ${BACKUP_SCRIPT} >> ${LOG_FILE} 2>&1 ${CRON_MARKER}"

if [ "$(id -u)" -ne 0 ]; then
  echo "ERROR: run this as root (it installs a cron job for root)." >&2
  exit 1
fi

if [ ! -x "$BACKUP_SCRIPT" ]; then
  echo "ERROR: ${BACKUP_SCRIPT} not found or not executable." >&2
  exit 1
fi

EXISTING=$(crontab -l 2>/dev/null | grep -F "$CRON_MARKER" || true)
if [ -n "$EXISTING" ]; then
  echo "Already installed:"
  echo "  $EXISTING"
  echo "Nothing to do."
  exit 0
fi

NEW_CRONTAB=$(crontab -l 2>/dev/null || true)
if [ -n "$ALERT_EMAIL" ] && ! echo "$NEW_CRONTAB" | grep -q "^MAILTO="; then
  NEW_CRONTAB="MAILTO=${ALERT_EMAIL}
${NEW_CRONTAB}"
  echo "Set MAILTO=${ALERT_EMAIL} (only works if this VPS has a working local mail setup)."
fi
printf '%s\n%s\n' "$NEW_CRONTAB" "$CRON_LINE" | crontab -

echo "Installed. Backups will run daily at 02:15 UTC."
echo "Verify with: crontab -l"
echo "Logs will appear at: ${LOG_FILE}"
echo ""
echo "To run it manually right now (recommended, to verify it actually works):"
echo "  ${BACKUP_SCRIPT}"
