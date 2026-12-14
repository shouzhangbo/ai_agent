#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
IN=${1:?usage: restore_mysql.sh <backup.sql>}
docker compose exec -T mysql mysql -uagent -pagent < "$IN"
echo "restored from $IN"
