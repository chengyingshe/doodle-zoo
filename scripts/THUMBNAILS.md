# Animal WebP derivatives

Original objects and database image URLs remain unchanged. API fields select derivatives from a shared-storage inventory; missing variants fall back to original URLs. The API refreshes its process-local inventory at most once per 60 seconds, so worker/backfill results may take up to 60 seconds to appear. A storage inventory failure safely falls back to originals.

- Frames: longest edge 256, WebP q80 (map); 160, q80 (graph).
- Drawings: longest edge 640, q85 (panel); 160, q80 (graph fallback).
- No upscaling or cropping; alpha preserved.
- Key: `thumbs/<complete-original-key>/<size>-<sha256-of-webp-bytes>.webp`.
- Metadata: `Content-Type: image/webp`, `Cache-Control: public, max-age=31536000, immutable`.
- Frame retries can create another hash version; all versions are removed with the animal through the existing deletion outbox/retry mechanism.
- Generation failures log exceptions but do not prevent birth.
- The keeper portrait is served as `/scenes/keeper-portrait.webp`; the original public PNG is retained.

## Backfill

Run from the repository root against the deployed backend:

```sh
docker compose exec -T -e PYTHONPATH=/app backend python - < scripts/backfill-thumbs.py
# Inventory only:
docker compose exec -T -e PYTHONPATH=/app backend python - --dry-run < scripts/backfill-thumbs.py
```

Only drawings/frames currently referenced by animal rows are processed. An advisory transaction lock shared with birth/deletion prevents backfill from resurrecting released assets. Orphans are counted, never removed. Each source is re-encoded to derive the content hash; existing matching objects are skipped without uploads. Output reports processed source count, created/skipped derivative counts, combined derivative bytes, average bytes, orphan counts and errors. Run twice to prove idempotence.

## Verification

```sh
PYTHONPATH=backend python3 -m pytest backend -q
node scripts/test-thumbs.mjs /home/ubuntu/zoo-thumbs
# Live birth: invokes configured AI providers; creates and finally deletes one animal.
docker compose exec -T backend python - < scripts/smoke-thumbs.py
# While it prints BROWSER_READY and holds its fixture for 180 seconds:
EXPECTED_NODES=22 node scripts/test-thumbs.mjs /home/ubuntu/zoo-thumbs-birth
```

The browser test proxies real containers over loopback; it uses separate fresh contexts for 390/1440 cold loads and reuses each for warm navigation. Navigation plus resource `transferSize` is measured through all chunks and eight additional seconds of visible animation. After recording the cold sample, the test primes all frame variants outside the measured sample before warm navigation: live poses may otherwise request a previously unseen frame, which is a first download rather than a cache miss. API interaction tests and original/derived visual comparisons use separate contexts, outside the loading measurements. Tests perform ordinary collect/feed interactions.

Deployment must hold `/tmp/maxime-deploy.lock` and build services serially; `scripts/deploy-loading.sh` provides this flow without tags.
