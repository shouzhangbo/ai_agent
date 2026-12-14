#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT=${1:-backup-$(date +%Y%m%dT%H%M%S).sql}
docker compose exec -T mysql mysqldump \
  -uagent -pagent --single-transaction --databases \
  agent_platform temporal temporal_visibility > "$OUT"
echo "backup written to $OUT"
