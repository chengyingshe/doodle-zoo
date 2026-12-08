# Doodle Zoo deployment

Production deploys on tags matching `v*` through `.github/workflows/deploy.yml`.
Pushing a `v*` tag is the whole release action: the workflow SSHes to the
server, the server checks out that exact tag, rebuilds the Compose stack, and
health-checks it; the workflow then verifies the public site answers.

## How a deploy works

1. The workflow installs the `DEPLOY_SSH_KEY` secret and runs
   `ssh ubuntu@124.222.161.23 "deploy <tag>"`.
2. That key is restricted in `~ubuntu/.ssh/authorized_keys` with a forced
   command, so it can only run `/home/ubuntu/zoo-deploy.sh` — it cannot open
   a shell or run anything else.
3. `zoo-deploy.sh` validates `/home/ubuntu/.zoo-prod.env` (mode `600`,
   required keys present, values never printed), fetches tags over SSH
   (`git@github.com:chengyingshe/doodle-zoo.git`, 3 retries — HTTPS to GitHub
   is unreliable from this server), checks out the tag, runs
   `docker compose up -d --build`, then polls the backend `/health` and the
   Traefik routes (`/` and `/api/state`). Any failure exits non-zero and the
   Actions run goes red; the script logs the previous HEAD for rollback.
4. The workflow finally curls the public site (`/api/state`,
   `/api/world/graph`) from the GitHub runner as an end-to-end check.

## Required GitHub secret

- `DEPLOY_SSH_KEY`: private half of the dedicated deploy keypair. Its public
  half sits in `~ubuntu/.ssh/authorized_keys` as
  `command="/home/ubuntu/zoo-deploy.sh",restrict ssh-ed25519 ... zoo-deploy`.

Do not store application passwords or API keys in GitHub. They remain only in
`/home/ubuntu/.zoo-prod.env` on the server.

## Releasing

```bash
git tag v1.0.1
git push origin v1.0.1
```

Ordinary branch pushes do not deploy. To roll back, push the previous
version's tag again (or a new tag pointing at the older commit); the script
redeploys that exact code. After a deploy the server repo sits on a detached
HEAD at the deployed tag — the working tree always matches the running code.
To develop on the server, `git checkout main` first.

## Build notes

- The backend image installs Python packages from the Tsinghua PyPI mirror
  (`PIP_INDEX_URL` / `UV_INDEX_URL` in `backend/Dockerfile`); direct PyPI
  downloads from this server are slow enough to time out builds. Docker layer
  caching keeps code-only rebuilds fast (requirements are copied before app
  code in both Dockerfiles).
- `/data/disk/projects/zoo-prod/{postgres,minio,redis}` holds the data
  volumes; deploys never touch them.

## First-time setup (already done; for reference)

1. `/home/ubuntu/zoo` is the server clone; `origin` points at this repo.
2. `/home/ubuntu/.zoo-prod.env` exists with mode `600` and every variable in
   `.env.example`.
3. `traefik-net` exists and Traefik watches Docker labels.
4. The deploy keypair exists, its public half is in `authorized_keys` with
   the forced command above, and the private half is the `DEPLOY_SSH_KEY`
   repository secret.

For a new empty MinIO data directory, upload the repository-owned images once
after MinIO is healthy:

```bash
docker run --rm --network zoo-prod-net --env-file /home/ubuntu/.zoo-prod.env \
  -v /home/ubuntu/zoo/public/scenes:/seed/scenes:ro \
  -v /home/ubuntu/zoo/seed-animals:/seed/drawings:ro \
  -v /home/ubuntu/zoo/data/images:/seed/data-images:ro \
  -v /home/ubuntu/zoo/scripts/init-minio.sh:/init-minio.sh:ro \
  --entrypoint /init-minio.sh minio/mc:latest
```

This command only mirrors files already in the Git repository. It does not
download historical objects or seed database rows.

## Database migrations

The backend runs Alembic before opening its database pool. Empty databases upgrade to head. Before the first Alembic release, independently verify that an existing unversioned database already has all 22 legacy changes: startup stamps `0001_baseline` rather than replaying the legacy SQL. Never stamp a partially migrated database. A migration failure prevents the backend from becoming healthy.
