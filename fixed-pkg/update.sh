#!/bin/bash
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
SRC="${1:-$(dirname "$DIR")/lightrag}"
echo "同步: $SRC → $DIR/lightrag/"
rsync -a --delete --exclude='__pycache__' "$SRC/" "$DIR/lightrag/" 2>/dev/null \
  || cp -r "$SRC/." "$DIR/lightrag/"

# The mounted code and built WebUI are synchronized by the entrypoint.
cd "$DIR"
echo "重启..."
docker compose -f "$DIR/docker-compose.deploy.yml" restart lightrag
docker compose -f "$DIR/docker-compose.deploy.yml" logs --tail=5 lightrag
