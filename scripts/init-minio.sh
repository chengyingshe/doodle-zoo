#!/bin/sh
set -eu

mc alias set local http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD"
mc mb --ignore-existing local/zoo-images
mc anonymous set download local/zoo-images
mc mirror --overwrite /seed/scenes local/zoo-images/scenes
mc mirror --overwrite --exclude '*.json' --exclude '.gitkeep' /seed/drawings local/zoo-images/drawings
mc mirror --overwrite --exclude '.gitkeep' /seed/data-images local/zoo-images/drawings/repository-data
mc rm --force local/zoo-images/scenes/.gitkeep >/dev/null 2>&1 || true
mc rm --force local/zoo-images/drawings/repository-data/.gitkeep >/dev/null 2>&1 || true
