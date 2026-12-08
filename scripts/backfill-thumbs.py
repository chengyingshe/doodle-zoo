#!/usr/bin/env python3
"""Generate referenced animal WebPs; never modify originals or database rows.

Usage: python3 scripts/backfill-thumbs.py [--dry-run]
Requires backend dependencies and DATABASE_URL / MINIO_* environment variables.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import asyncpg
from app.infra.storage import get_object, minio_client
from app.infra.thumbnails import generate_thumbnails, object_key


def referenced_keys(row):
    frames = row["frames"] or {}
    if isinstance(frames, str):
        frames = json.loads(frames)
    return {key for value in [row["image_key"], row["image_url"], *frames.values()]
            if (key := object_key(value)) and key.startswith(("drawings/", "frames/"))}


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="inventory only; no uploads")
    args = parser.parse_args()
    conn = await asyncpg.connect(os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1))
    report = dict(processed=0, created=0, skipped=0, bytes=0, failed=0)
    seen = set()
    try:
        client = minio_client()
        objects = await asyncio.to_thread(lambda: {o.object_name: o.size for o in client.list_objects(
            os.environ["MINIO_BUCKET"], recursive=True)})
        rows = await conn.fetch("SELECT id,image_key,image_url,frames FROM animals ORDER BY id")
        referenced = set().union(*(referenced_keys(row) for row in rows)) if rows else set()
        report["referenced_sources"] = len(referenced)
        report["orphan_frames_skipped"] = sum(k.startswith("frames/") and k not in referenced for k in objects)
        report["orphan_drawings_skipped"] = sum(k.startswith("drawings/") and k not in referenced for k in objects)
        if not args.dry_run:
            for row in rows:
                # Same lock as birth/deletion: do not resurrect a released asset.
                async with conn.transaction():
                    await conn.execute("SELECT pg_advisory_xact_lock($1)", row["id"])
                    current = await conn.fetchrow("SELECT image_key,image_url,frames FROM animals WHERE id=$1", row["id"])
                    if not current:
                        continue
                    for key in sorted(referenced_keys(current) - seen):
                        seen.add(key)
                        try:
                            data = await asyncio.to_thread(get_object, key)
                            result = await asyncio.to_thread(generate_thumbnails, key, data, client=client, existing=objects)
                            report["processed"] += 1
                            for field in ("created", "skipped", "bytes"):
                                report[field] += result[field]
                        except Exception as exc:
                            report["failed"] += 1
                            print(f"Failed {key}: {type(exc).__name__}: {exc}", file=sys.stderr)
        count = report["created"] + report["skipped"]
        report["average_bytes"] = round(report["bytes"] / count, 2) if count else 0
        report["dry_run"] = args.dry_run
        print(json.dumps(report, indent=2))
        return bool(report["failed"])
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
