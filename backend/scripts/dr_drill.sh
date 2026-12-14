#!/usr/bin/env bash
# Non-destructive DR drill: backup -> restart services -> health check.
set -euo pipefail
cd "$(dirname "$0")/../.."

OUT="drill-$(date +%Y%m%dT%H%M%S).sql"
bash backend/scripts/backup_mysql.sh "$OUT"
test -s "$OUT"

docker compose restart api dispatcher worker relay scheduler assistant-scanner device-gateway
sleep 5
curl -fsS localhost:8000/healthz >/dev/null
echo "dr drill ok: $OUT"
