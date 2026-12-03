#!/usr/bin/env bash
# infra/scripts/install-portainer.sh — RUN THIS ONCE ON THE VPS to deploy Portainer.
#
# Portainer is an operations dashboard for SPARK's containers (health, uptime,
# start/stop/restart/update controls). It is intentionally NOT part of the
# SPARK application stack — see infra/portainer/docker-compose.yml for the
# full rationale. This script only ever touches that one compose file; it
# never touches docker-compose.prod.yml or docker-compose.prod.selfhosted.yml.
#
# PREREQUISITE — do this BEFORE running this script (one-time, manual,
# outside this repo since it's your own DNS provider):
#   1. Add a DNS A record: portainer.spark.sanjivo.com -> this VPS's IP
#      (same IP the other spark.sanjivo.com / api.spark.sanjivo.com records
#      already point to). Wait for it to actually resolve — check with:
#        dig +short portainer.spark.sanjivo.com
#      before continuing; certbot will fail the challenge if DNS isn't live.
#   2. Issue a real, standalone Let's Encrypt certificate for it (nginx
#      already serves the ACME HTTP-01 challenge for this hostname — see
#      gateway/nginx.conf — so this is the same `certbot` your existing
#      domains already use, just one more `-d`):
#        sudo certbot certonly --webroot -w /var/www/certbot \
#          -d portainer.spark.sanjivo.com \
#          --deploy-hook "docker restart portainer"
#      The --deploy-hook means every future automatic renewal of just this
#      certificate also restarts the Portainer container to pick up the
#      new file — no separate cron job needed, this is certbot's own
#      standard mechanism, saved permanently in its renewal config.
#      (First time only: before Portainer has ever started, the deploy-hook
#      will simply fail silently since there's no "portainer" container yet
#      to restart — harmless, ignore it; the fresh cert is still issued.)
#
# Idempotent: safe to re-run. If Portainer is already running, this just
# confirms that and exits — it will not recreate or reset anything.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
INFRA_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="${INFRA_DIR}/portainer/docker-compose.yml"
CERT_PATH="/etc/letsencrypt/live/portainer.spark.sanjivo.com/fullchain.pem"

if [ ! -f "$COMPOSE_FILE" ]; then
  echo "ERROR: ${COMPOSE_FILE} not found. Run this from an up-to-date checkout." >&2
  exit 1
fi

if [ ! -f "$CERT_PATH" ]; then
  echo "ERROR: no certificate found at ${CERT_PATH}." >&2
  echo "Run the certbot command in this script's own header comment first" >&2
  echo "(DNS must already resolve to this VPS before certbot will succeed)." >&2
  exit 1
fi

cd "${INFRA_DIR}/portainer" || exit

if docker ps --format '{{.Names}}' | grep -qx "portainer"; then
  echo "[install-portainer] Portainer is already running. Nothing to do."
  echo "[install-portainer] Current status:"
  docker ps --filter "name=portainer" --format "table {{.Names}}\t{{.Image}}\t{{.Status}}"
  exit 0
fi

FIRST_RUN=true
if docker volume inspect portainer_data >/dev/null 2>&1; then
  FIRST_RUN=false
fi

echo "[install-portainer] Pulling portainer/portainer-ce:2.45.3 ..."
docker compose -f docker-compose.yml pull

echo "[install-portainer] Starting Portainer ..."
docker compose -f docker-compose.yml up -d

sleep 2
docker ps --filter "name=portainer" --format "table {{.Names}}\t{{.Image}}\t{{.Status}}"

echo ""
echo "============================================================"
echo " Portainer is up, serving a REAL certificate (no browser"
echo " trust warning)."
echo ""
echo " Open:  https://portainer.spark.sanjivo.com:9443"
echo ""
if [ "$FIRST_RUN" = "true" ]; then
  echo " FIRST-TIME SETUP: you have 5 MINUTES from right now to open"
  echo " that URL and create the admin username + password."
  echo ""
  echo " If you miss the 5-minute window, Portainer locks the setup"
  echo " page and you must reset it — run:"
  echo "   docker compose -f ${COMPOSE_FILE} down"
  echo "   docker volume rm portainer_data"
  echo "   bash ${SCRIPT_DIR}/install-portainer.sh"
  echo " (this only resets Portainer's own admin account — it does"
  echo "  NOT touch any SPARK container, database, or data)."
else
  echo " Existing Portainer data volume found — log in with your"
  echo " existing admin account (no new setup needed)."
fi
echo ""
echo " One-time reminder: if you ran the certbot command in this"
echo " script's header BEFORE Portainer ever started, its deploy-hook"
echo " ('docker restart portainer') had nothing to restart yet on"
echo " that first run. That's fine — it's already saved for every"
echo " future renewal from now on. No action needed."
echo ""
echo " Firewall: port 9443 is intentionally left open to all (not"
echo " restricted to one IP) since you connect from multiple"
echo " networks — Portainer's own login is the access gate, not the"
echo " firewall. If this ever changes, restrict with:"
echo "   sudo ufw allow from <your-ip> to any port 9443 proto tcp"
echo "============================================================"
