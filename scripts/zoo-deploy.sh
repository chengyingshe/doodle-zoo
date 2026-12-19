#!/usr/bin/env bash
# Doodle Zoo production deploy.
# Invoked via the restricted deploy SSH key:  ssh ubuntu@server "deploy vX.Y.Z"
# Also runnable manually:                      /home/ubuntu/zoo-deploy.sh vX.Y.Z
set -euo pipefail

# 全机部署互斥锁：2026-12-02 两次并行构建压垮 3.6GB 服务器后定，与 homepage 共用同一把锁，部署排队执行
exec 9>/tmp/maxime-deploy.lock
# 等锁心跳：静默等待会让部署 SSH 连接被中间链路断开（2026-12-04 homepage v1.3.0 实发：
# 等锁约 15 分钟无输出，连接被断，构建撞断连中止、step 2h14m 后才以 255 失败），每 20 秒输出一行保活
waited=0
until flock -n 9; do
  echo "[deploy] waiting for deploy lock... ${waited}s"
  sleep 20
  waited=$((waited + 20))
  if [ "$waited" -ge 1800 ]; then echo "ERROR: deploy lock wait timeout after 1800s" >&2; exit 1; fi
done
echo "[deploy] deploy lock acquired (waited ${waited}s)"

REPO=/home/ubuntu/zoo
ENV_FILE=/home/ubuntu/zoo/.env
REMOTE_SSH=git@github.com:chengyingshe/doodle-zoo.git

log() { echo "[zoo-deploy $(date '+%F %T %Z')] $*"; }

# --- resolve tag ---
TAG=""
if [ -n "${SSH_ORIGINAL_COMMAND:-}" ]; then
  set -- $SSH_ORIGINAL_COMMAND
  if [ "${1:-}" = "deploy" ] && [ -n "${2:-}" ]; then TAG="$2"; fi
elif [ -n "${1:-}" ]; then
  TAG="$1"
fi
if ! printf '%s' "$TAG" | grep -qE '^v[0-9A-Za-z][0-9A-Za-z._-]*$'; then
  log "ERROR: invalid or missing tag (got: '${TAG:-}'); usage: deploy vX.Y.Z"
  exit 2
fi
log "deploying tag $TAG"

# --- env checks (values never printed) ---
[ -f "$ENV_FILE" ] || { log "ERROR: $ENV_FILE missing"; exit 1; }
[ "$(stat -c '%a' "$ENV_FILE")" = "600" ] || { log "ERROR: $ENV_FILE must be mode 600"; exit 1; }
for key in POSTGRES_PASSWORD MINIO_ROOT_USER MINIO_ROOT_PASSWORD DATABASE_URL REDIS_URL MINIO_ENDPOINT MINIO_ACCESS_KEY MINIO_SECRET_KEY MINIO_BUCKET LLM_BASE_URL LLM_API_KEY LLM_CHAT_MODEL LLM_VISION_MODEL IMAGE_BASE_URL IMAGE_API_KEY IMAGE_MODEL ADMIN_TOKEN RABBITMQ_DEFAULT_USER RABBITMQ_DEFAULT_PASS CELERY_BROKER_URL CELERY_RESULT_BACKEND; do
  grep -qE "^${key}=.+" "$ENV_FILE" || { log "ERROR: required variable $key missing or empty"; exit 1; }
done

cd "$REPO"
PREV_HEAD=$(git rev-parse HEAD)
log "HEAD before deploy: $PREV_HEAD"

# --- fetch via SSH (HTTPS to GitHub is unreliable from this server) ---
fetched=0
for attempt in 1 2 3; do
  if git fetch "$REMOTE_SSH" --tags; then fetched=1; break; fi
  log "fetch attempt $attempt failed; retrying in 20s"
  sleep 20
done
[ "$fetched" = 1 ] || { log "ERROR: git fetch failed after 3 attempts"; exit 1; }

git rev-parse -q --verify "refs/tags/$TAG" >/dev/null || { log "ERROR: tag $TAG not found after fetch"; exit 1; }
git checkout -f "$TAG"
log "checked out $TAG at $(git rev-parse HEAD)"
git submodule update --init --recursive
log "submodules initialized at $(git -C backend/vendor/world-harness rev-parse HEAD)"

docker compose config -q
log "building and starting stack (layer cache on)..."
docker compose up -d --build

# Ensure every service actually started; compose can return with dependents
# stuck in Created when backend health is slow.
for i in $(seq 1 30); do
  created=$(docker compose ps -a --format '{{.Service}} {{.State}}' | awk '$2=="created"{print $1}')
  if [ -n "$created" ]; then
    echo "services still Created: $created — starting them"
    docker compose up -d $created
  fi
  running=$(docker compose ps --format '{{.Service}}' | wc -l)
  total=$(docker compose ps -a --format '{{.Service}}' | wc -l)
  if [ "$running" -eq "$total" ]; then break; fi
  sleep 10
done
docker compose ps

# --- health checks ---
log "waiting for backend health..."
ok=0
for i in $(seq 1 30); do
  if docker compose exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)" >/dev/null 2>&1; then ok=1; break; fi
  sleep 5
done
[ "$ok" = 1 ] || { log "ERROR: backend health failed after ~150s (previous HEAD $PREV_HEAD; redeploy that tag to roll back)"; docker compose ps; exit 1; }

log "checking routes via Traefik (retrying while Traefik picks up new containers)..."
routes_ok=0
code_state=000
code_home=000
for i in $(seq 1 12); do
  code_state=$(curl -sk -o /dev/null -w '%{http_code}' -H 'Host: zoo.maxime-she.site' 'https://127.0.0.1/api/state?deviceId=deploy-health' || echo 000)
  code_home=$(curl -sk -o /dev/null -w '%{http_code}' -H 'Host: zoo.maxime-she.site' 'https://127.0.0.1/' || echo 000)
  if [ "$code_state" = "200" ] && [ "$code_home" = "200" ]; then routes_ok=1; break; fi
  sleep 5
done
log "state=$code_state home=$code_home"
[ "$routes_ok" = 1 ] || { log "ERROR: route check failed after ~60s (previous HEAD $PREV_HEAD)"; exit 1; }

docker compose ps
log "deploy of $TAG OK (HEAD $(git rev-parse HEAD))"
