#!/usr/bin/env bash
# infra/scripts/install-portainer.sh — RUN THIS ONCE ON THE VPS to deploy Portainer.
#
# Portainer is an operations dashboard for SPARK's containers (health, uptime,
# start/stop/restart/update controls). It is intentionally NOT part of the
# SPARK application stack — see infra/portainer/docker-compose.yml for the
# full rationale. This script only ever touches that one compose file; it
# never touches docker-compose.prod.yml or docker-compose.prod.selfhosted.yml.
#
# Idempotent: safe to re-run. If Portainer is already running, this just
# confirms that and exits — it will not recreate or reset anything.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
INFRA_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="${INFRA_DIR}/portainer/docker-compose.yml"

if [ ! -f "$COMPOSE_FILE" ]; then
  echo "ERROR: ${COMPOSE_FILE} not found. Run this from an up-to-date checkout." >&2
  exit 1
fi

cd "${INFRA_DIR}/portainer"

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

PUBLIC_IP=$(curl -s -4 --max-time 3 ifconfig.me 2>/dev/null || echo "<your-vps-ip>")

echo ""
echo "============================================================"
echo " Portainer is up."
echo ""
echo " Open:  https://${PUBLIC_IP}:9443"
echo " (your browser will warn about a self-signed certificate —"
echo "  that's expected; proceed past the warning)"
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
echo " Firewall: if this VPS uses ufw, make sure port 9443 is allowed:"
echo "   sudo ufw status"
echo "   sudo ufw allow 9443/tcp     # open to everyone (ok since login-protected)"
echo " To restrict it to only your own IP instead (recommended if your"
echo " home/office IP is fixed):"
echo "   sudo ufw allow from <your-ip> to any port 9443 proto tcp"
echo "============================================================"
