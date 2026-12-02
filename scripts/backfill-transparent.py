#!/usr/bin/env python3
"""Idempotently normalize stored animal drawings and frames to transparent PNG."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from io import BytesIO
from urllib.parse import urlparse

import asyncpg
from PIL import Image

from app.core import get_object, public_url, put_object
from app.imaging import ensure_transparent_png


def alpha_ratio(data: bytes) -> float:
    image = Image.open(BytesIO(data)).convert("RGBA")
    return image.getchannel("A").histogram()[0] / (image.width * image.height)


def frame_key(value: str) -> str:
    path = urlparse(value).path
    marker = "/zoo-images/"
    return path.split(marker, 1)[1] if marker in path else path.lstrip("/")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="upload replacements and update PostgreSQL")
    args = parser.parse_args()
    import os
    dsn = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch("SELECT id,name,image_key,frames FROM animals WHERE birth_status='born' ORDER BY id")
        report = []
        for row in rows:
            drawing = await asyncio.to_thread(get_object, row["image_key"])
            drawing_before = alpha_ratio(drawing)
            drawing_key = row["image_key"]
            if drawing_before <= .02:
                drawing = await asyncio.to_thread(ensure_transparent_png, drawing)
                drawing_key = f"drawings/{hashlib.md5(drawing).hexdigest()}.png"
                if args.apply:
                    await asyncio.to_thread(put_object, drawing_key, drawing)
                    await conn.execute("UPDATE animals SET image_key=$2,image_url=$3 WHERE id=$1", row["id"], drawing_key, public_url(drawing_key))
                    await conn.execute("UPDATE personas SET source_image_key=$2 WHERE animal_id=$1", row["id"], drawing_key)
            elif args.apply:
                # Drawing already transparent: still heal stale serving references
                # (image_url / personas.source_image_key may point at an older object).
                await conn.execute("UPDATE animals SET image_url=$2 WHERE id=$1 AND image_url IS DISTINCT FROM $2", row["id"], public_url(drawing_key))
                await conn.execute("UPDATE personas SET source_image_key=$2 WHERE animal_id=$1 AND source_image_key IS DISTINCT FROM $2", row["id"], drawing_key)
            raw_frames = row["frames"] or {}
            frames = json.loads(raw_frames) if isinstance(raw_frames, str) else dict(raw_frames)
            frame_results = {}
            changed = False
            for pose, value in frames.items():
                key = frame_key(value)
                data = await asyncio.to_thread(get_object, key)
                before = alpha_ratio(data)
                if before <= .02:
                    data = await asyncio.to_thread(ensure_transparent_png, data)
                    key = f"frames/{row['id']}-{pose}-{hashlib.md5(data).hexdigest()}.png"
                    if args.apply:
                        await asyncio.to_thread(put_object, key, data)
                    frames[pose] = public_url(key); changed = True
                frame_results[pose] = round(alpha_ratio(data) * 100, 2)
            if changed and args.apply:
                await conn.execute("UPDATE animals SET frames=$2::jsonb WHERE id=$1", row["id"], json.dumps(frames))
            report.append({"id": row["id"], "name": row["name"], "drawing": round(alpha_ratio(drawing) * 100, 2), "frames": frame_results})
        print(json.dumps({"applied": args.apply, "animals": report}, ensure_ascii=False, indent=2))
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
