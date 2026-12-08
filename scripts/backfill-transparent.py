#!/usr/bin/env python3
"""Idempotently normalize and alpha-trim stored animal drawings and frames."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from io import BytesIO
from urllib.parse import urlparse

import asyncpg
from PIL import Image

from app.infra.storage import get_object, public_url, put_object
from app.infra.imaging import ensure_transparent_png, trim_alpha


def open_rgba(data: bytes) -> Image.Image:
    return Image.open(BytesIO(data)).convert("RGBA")


def as_png(image: Image.Image) -> bytes:
    output = BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def alpha_ratio(image: Image.Image) -> float:
    return image.getchannel("A").histogram()[0] / max(1, image.width * image.height)


def alpha_bbox(image: Image.Image) -> tuple[int, int, int, int] | None:
    return image.getchannel("A").getbbox()


def is_trimmed(image: Image.Image, limit: float = 0.03) -> bool:
    bbox = alpha_bbox(image)
    if bbox is None:
        return True
    left, top, right, bottom = bbox
    margins = (
        left / image.width,
        top / image.height,
        (image.width - right) / image.width,
        (image.height - bottom) / image.height,
    )
    return min(margins) > 0 and max(margins) <= limit


def frame_key(value: str) -> str:
    path = urlparse(value).path
    marker = "/zoo-images/"
    return path.split(marker, 1)[1] if marker in path else path.lstrip("/")


def normalize(data: bytes) -> Image.Image:
    """Remove an opaque background but defer trimming for frame union crops."""
    return open_rgba(ensure_transparent_png(data, trim=False))


def union_is_trimmed(images: dict[str, Image.Image], limit: float = 0.03) -> bool:
    if not images or len({image.size for image in images.values()}) != 1:
        return False
    width, height = next(iter(images.values())).size
    boxes = [bbox for image in images.values() if (bbox := alpha_bbox(image))]
    if not boxes:
        return True
    union = (
        min(box[0] for box in boxes), min(box[1] for box in boxes),
        max(box[2] for box in boxes), max(box[3] for box in boxes),
    )
    margins = (
        union[0] / width, union[1] / height,
        (width - union[2]) / width, (height - union[3]) / height,
    )
    return min(margins) > 0 and max(margins) <= limit


def union_crop(images: dict[str, Image.Image], padding_ratio: float = 0.02) -> dict[str, Image.Image]:
    width = max(image.width for image in images.values())
    height = max(image.height for image in images.values())
    canvases: dict[str, Image.Image] = {}
    boxes = []
    for pose, image in images.items():
        canvas = Image.new("RGBA", (width, height))
        canvas.alpha_composite(image, (0, 0))
        canvases[pose] = canvas
        bbox = alpha_bbox(canvas)
        if bbox:
            boxes.append(bbox)
    if not boxes:
        return canvases
    pad_x = max(1, round(width * padding_ratio))
    pad_y = max(1, round(height * padding_ratio))
    union = (
        min(box[0] for box in boxes), min(box[1] for box in boxes),
        max(box[2] for box in boxes), max(box[3] for box in boxes),
    )
    result = {}
    for pose, image in canvases.items():
        content = image.crop(union)
        framed = Image.new("RGBA", (content.width + 2 * pad_x, content.height + 2 * pad_y))
        framed.alpha_composite(content, (pad_x, pad_y))
        result[pose] = framed
    return result


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="upload replacements and update PostgreSQL")
    args = parser.parse_args()
    dsn = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch("SELECT id,name,image_key,frames FROM animals WHERE birth_status='born' ORDER BY id")
        report = []
        for row in rows:
            original_data = await asyncio.to_thread(get_object, row["image_key"])
            original = open_rgba(original_data)
            drawing_before = original.size
            drawing = normalize(original_data)
            drawing_changed = not is_trimmed(drawing)
            if drawing_changed:
                drawing = trim_alpha(drawing)
                drawing_data = as_png(drawing)
                drawing_key = f"drawings/{hashlib.md5(drawing_data).hexdigest()}.png"
                if args.apply:
                    await asyncio.to_thread(put_object, drawing_key, drawing_data)
            else:
                drawing_key = row["image_key"]
            if args.apply:
                # Always synchronize serving/persona references, including already-transparent images.
                await conn.execute(
                    "UPDATE animals SET image_key=$2,image_url=$3 WHERE id=$1",
                    row["id"], drawing_key, public_url(drawing_key),
                )
                await conn.execute(
                    "UPDATE personas SET source_image_key=$2 WHERE animal_id=$1",
                    row["id"], drawing_key,
                )

            raw_frames = row["frames"] or {}
            frames = json.loads(raw_frames) if isinstance(raw_frames, str) else dict(raw_frames)
            frame_images: dict[str, Image.Image] = {}
            old_keys: dict[str, str] = {}
            for pose, value in frames.items():
                old_keys[pose] = frame_key(value)
                data = await asyncio.to_thread(get_object, old_keys[pose])
                frame_images[pose] = normalize(data)

            frames_trimmed = union_is_trimmed(frame_images)
            frame_changed = bool(frame_images) and not frames_trimmed
            cropped = union_crop(frame_images) if frame_changed else frame_images
            frame_results = {}
            for pose, image in cropped.items():
                key = old_keys[pose]
                if frame_changed:
                    data = as_png(image)
                    key = f"frames/{row['id']}-{pose}-{hashlib.md5(data).hexdigest()}.png"
                    frames[pose] = public_url(key)
                    if args.apply:
                        await asyncio.to_thread(put_object, key, data)
                frame_results[pose] = {
                    "size": list(image.size),
                    "alpha_percent": round(alpha_ratio(image) * 100, 2),
                    "bbox": list(alpha_bbox(image) or ()),
                }
            if frame_changed and args.apply:
                await conn.execute("UPDATE animals SET frames=$2::jsonb WHERE id=$1", row["id"], json.dumps(frames))
            report.append({
                "id": row["id"],
                "name": row["name"],
                "drawing": {
                    "before": list(drawing_before),
                    "after": list(drawing.size),
                    "alpha_percent": round(alpha_ratio(drawing) * 100, 2),
                    "bbox": list(alpha_bbox(drawing) or ()),
                    "changed": drawing_changed,
                },
                "frames_union_cropped": frame_changed,
                "frames": frame_results,
            })
        print(json.dumps({"applied": args.apply, "animals": report}, ensure_ascii=False, indent=2))
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
