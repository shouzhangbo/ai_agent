#!/usr/bin/env bash
# P1 crash-recovery smoke test against the real stack.
# Usage: bash backend/scripts/recovery_smoke.sh
set -euo pipefail

BASE=${BASE:-http://localhost:8000}
AUTH=${AUTH:-"Authorization: Bearer dev:tenant-1:user-1"}

echo "1) create execution"
RESP=$(curl -s -X POST "$BASE/v1/executions" \
  -H "$AUTH" -H 'Content-Type: application/json' \
  -H "Idempotency-Key: recovery-$(date +%s)" \
  -d '{"prompt":"用工具查询并总结"}')
echo "$RESP"
ID=$(echo "$RESP" | python3 -c 'import sys,json;print(json.load(sys.stdin)["execution"]["id"])')

echo "2) kill worker"
docker compose kill worker || true
sleep 2

echo "3) restart worker"
docker compose start worker || true

echo "4) poll status"
for i in $(seq 1 30); do
  STATUS=$(curl -s "$BASE/v1/executions/$ID" -H "$AUTH" \
    | python3 -c 'import sys,json;print(json.load(sys.stdin)["status"])')
  echo "  status=$STATUS"
  case "$STATUS" in
    SUCCEEDED|FAILED|CANCELLED) break ;;
  esac
  sleep 2
done

echo "5) events"
curl -s "$BASE/v1/executions/$ID/events?after_seq=0" -H "$AUTH" | tail -5 || true
