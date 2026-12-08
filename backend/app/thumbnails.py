"""Content-addressed derivatives and a process-local, bounded-age object index.

One recursive LIST per minute (not one HEAD per animal). Failed refreshes use
original URLs; workers/backfills become visible to API processes within 60s.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import threading
import time
from io import BytesIO
from urllib.parse import urlsplit

from .infra.storage import minio_client, public_url
from app.infra.imaging import webp_thumbnail

log = logging.getLogger(__name__)
CACHE_CONTROL = "public, max-age=31536000, immutable"
_index: dict[tuple[str, int], str] = {}
_expires = 0.0
_lock = threading.Lock()


def object_key(value: str | None) -> str | None:
    if not value:
        return None
    path = urlsplit(value).path
    if "/img/" in path:
        tail = path.split("/img/", 1)[1]
        return tail.split("/", 1)[1] if "/" in tail else None
    return path.lstrip("/") if not urlsplit(value).scheme else None


def derivative_prefix(key: str) -> str:
    return f"thumbs/{key}/"


def derivative_key(key: str, size: int, data: bytes) -> str:
    return f"{derivative_prefix(key)}{size}-{hashlib.sha256(data).hexdigest()}.webp"


def refresh_index() -> None:
    global _index, _expires
    if time.monotonic() < _expires:
        return
    with _lock:
        if time.monotonic() < _expires:
            return
        found = {}
        dates = {}
        try:
            for obj in minio_client().list_objects(os.environ["MINIO_BUCKET"], prefix="thumbs/", recursive=True):
                source, _, filename = obj.object_name[7:].rpartition("/")
                size, sep, digest = filename.partition("-")
                if not sep or not size.isdigit() or not digest.endswith(".webp"):
                    continue
                slot = (source, int(size))
                stamp = obj.last_modified.timestamp() if obj.last_modified else 0
                if slot not in dates or stamp >= dates[slot]:
                    dates[slot] = stamp
                    found[slot] = obj.object_name
            _index = found
        except Exception:
            log.exception("Thumbnail index unavailable; serving original images")
            _index = {}
        _expires = time.monotonic() + 60


async def refresh_thumbnails() -> None:
    if time.monotonic() >= _expires:
        await asyncio.to_thread(refresh_index)


def image_fields(row) -> dict:
    original = row.get("imageUrl") or row.get("image_url") or ""
    source = object_key(row.get("image_key") or original)
    frames = row.get("frames") or {}

    def url(key, size, fallback):
        derived = _index.get((key, size))
        return public_url(derived) if derived else fallback

    walk = frames.get("walk1")
    return {
        "mediumUrl": url(source, 640, original),
        "thumbUrl": url(object_key(walk) if walk else source, 160, walk or original),
        "frameThumbs": {pose: url(object_key(value), 256, value) for pose, value in frames.items()},
    }


def generate_thumbnails(key: str, data: bytes, *, client=None, existing=None) -> dict:
    """Upload only absent variants; original bytes/objects are never changed."""
    client = client or minio_client()
    bucket = os.environ["MINIO_BUCKET"]
    if existing is None:
        existing = {obj.object_name: obj.size for obj in client.list_objects(
            bucket, prefix=derivative_prefix(key), recursive=True)}
    specs = ((256, 80), (160, 80)) if key.startswith("frames/") else ((640, 85), (160, 80))
    result = {"created": 0, "skipped": 0, "bytes": 0}
    for size, quality in specs:
        encoded = webp_thumbnail(data, size, quality)
        target = derivative_key(key, size, encoded)
        if target in existing:
            result["skipped"] += 1
        else:
            client.put_object(bucket, target, BytesIO(encoded), len(encoded),
                              content_type="image/webp", metadata={"Cache-Control": CACHE_CONTROL})
            result["created"] += 1
        result["bytes"] += len(encoded)
        with _lock:
            _index[(key, size)] = target
    return result


def generate_thumbnails_safe(key: str, data: bytes) -> None:
    try:
        generate_thumbnails(key, data)
    except Exception:
        log.exception("Thumbnail generation failed for %s; original retained", key)


def remove_derivatives(client, bucket: str, key: str) -> None:
    # Prefix includes the complete original key and slash: never match siblings.
    for obj in client.list_objects(bucket, prefix=derivative_prefix(key), recursive=True):
        client.remove_object(bucket, obj.object_name)
    with _lock:
        for slot in list(_index):
            if slot[0] == key:
                _index.pop(slot, None)
