#!/usr/bin/env bash
# Manual main deployment, no tags; same machine-wide lock as tagged releases.
set -euo pipefail
cd "$(dirname "$0")/.."
exec 9>/tmp/maxime-deploy.lock
flock -w 1800 9
printf 'deploy-lock-acquired %s\n' "$(date -Is)"
docker compose config -q
# Explicitly serialize services, including the two services sharing backend context.
for service in backend worker frontend; do
    docker compose build "$service"
done
docker compose up -d --no-build --wait --wait-timeout 900
printf 'deployed-head %s\n' "$(git rev-parse HEAD)"
docker compose ps --format '{{.Service}} {{.Health}}'
docker compose exec -T frontend cat /usr/share/nginx/html/index.html
