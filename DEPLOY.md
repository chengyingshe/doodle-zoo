# Doodle Zoo deployment

Production deploys on tags matching `v*` through `.github/workflows/deploy.yml`.

## Required GitHub secret

- `DEPLOY_SSH_KEY`: private SSH key that can log in as `ubuntu` on the production server.

Do not store application passwords or API keys in GitHub. They remain only in `/home/ubuntu/.zoo-prod.env` on the server.

## Before the first tag

1. Confirm `/home/ubuntu/zoo` is the intended Git clone and its `origin` points to this repository.
2. Confirm `/home/ubuntu/.zoo-prod.env` exists, has mode `600`, and contains every variable listed in `.env.example`.
3. Confirm `traefik-net` exists and Traefik watches Docker labels.
4. Confirm `/data/disk/projects/zoo-prod/{postgres,minio,redis}` exists with sufficient free space.
5. Add the `DEPLOY_SSH_KEY` repository secret and verify its public key is authorized for the server account.
6. Leave DNS unchanged until a human approves the cutover. Before that, validate with the server IP plus a `Host: zoo.maxime-she.site` header or from the Docker networks.
7. Push a committed tag such as `v1.0.0`; ordinary branch pushes do not deploy.

The workflow retries GitHub fetch up to three times using HTTP/1.1, checks the external env without printing values, checks out the exact tag, rebuilds the Compose stack, and verifies backend health.

For a new empty MinIO data directory, upload the repository-owned images once after MinIO is healthy:

```bash
docker run --rm --network zoo-prod-net --env-file /home/ubuntu/.zoo-prod.env \
  -v /home/ubuntu/zoo/public/scenes:/seed/scenes:ro \
  -v /home/ubuntu/zoo/seed-animals:/seed/drawings:ro \
  -v /home/ubuntu/zoo/data/images:/seed/data-images:ro \
  -v /home/ubuntu/zoo/scripts/init-minio.sh:/init-minio.sh:ro \
  --entrypoint /init-minio.sh minio/mc:latest
```

This command only mirrors files already in the Git repository. It does not download historical objects or seed database rows.
