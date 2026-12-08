"""Image normalization helpers for the animal birth pipeline."""
from __future__ import annotations

from collections import deque
from io import BytesIO

from PIL import Image, ImageChops, ImageFilter, ImageStat


def webp_thumbnail(data: bytes, longest_edge: int, quality: int) -> bytes:
    """Downsample without cropping/upscaling; keep the original alpha canvas."""
    from PIL import features
    if not features.check("webp"):
        raise RuntimeError("Pillow WebP encoder is unavailable")
    with Image.open(BytesIO(data)) as source:
        image = source.convert("RGBA")
        image.thumbnail((longest_edge, longest_edge), Image.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, format="WEBP", quality=quality, method=6)
        return output.getvalue()


def _as_png(image: Image.Image) -> bytes:
    output = BytesIO()
    image.convert("RGBA").save(output, format="PNG", optimize=True)
    return output.getvalue()


def trim_alpha(image: Image.Image, padding_ratio: float = 0.02) -> Image.Image:
    """Crop transparent edges while retaining a small transparent border."""
    image = image.convert("RGBA")
    bbox = image.getchannel("A").getbbox()
    if bbox is None:
        return image
    pad_x = max(1, round(image.width * padding_ratio))
    pad_y = max(1, round(image.height * padding_ratio))
    left, top, right, bottom = bbox
    content = image.crop(bbox)
    result = Image.new("RGBA", (content.width + 2 * pad_x, content.height + 2 * pad_y))
    result.alpha_composite(content, (pad_x, pad_y))
    return result


def ensure_transparent_png(data: bytes, *, trim: bool = True) -> bytes:
    """Return a PNG with connected, background-coloured edge pixels removed.

    Already-transparent images take a fast path. Processing errors never escape:
    the original image is still converted to PNG where possible, and truly
    unreadable input is returned unchanged so image cleanup cannot block birth.
    """
    image: Image.Image | None = None
    try:
        image = Image.open(BytesIO(data)).convert("RGBA")
        alpha = image.getchannel("A")
        transparent = alpha.histogram()[0]
        if transparent / max(1, image.width * image.height) > 0.02:
            return _as_png(trim_alpha(image) if trim else image)

        width, height = image.size
        pixels = image.load()
        edge_rgb = Image.new("RGB", (2 * width + 2 * height, 1))
        edge = edge_rgb.load()
        samples = (
            [pixels[x, 0][:3] for x in range(width)]
            + [pixels[x, height - 1][:3] for x in range(width)]
            + [pixels[0, y][:3] for y in range(height)]
            + [pixels[width - 1, y][:3] for y in range(height)]
        )
        for index, colour in enumerate(samples):
            edge[index, 0] = colour
        mean = tuple(round(value) for value in ImageStat.Stat(edge_rgb).mean)

        visited = bytearray(width * height)
        rgb = image.convert("RGB").tobytes()
        queue: deque[int] = deque()
        queue.extend(range(width))
        queue.extend(range((height - 1) * width, height * width))
        queue.extend(y * width for y in range(1, height - 1))
        queue.extend(y * width + width - 1 for y in range(1, height - 1))
        while queue:
            offset = queue.popleft()
            if visited[offset]:
                continue
            byte_offset = offset * 3
            if (abs(rgb[byte_offset] - mean[0]) > 32
                    or abs(rgb[byte_offset + 1] - mean[1]) > 32
                    or abs(rgb[byte_offset + 2] - mean[2]) > 32):
                continue
            visited[offset] = 1
            x = offset % width
            if x: queue.append(offset - 1)
            if x + 1 < width: queue.append(offset + 1)
            if offset >= width: queue.append(offset - width)
            if offset + width < width * height: queue.append(offset + width)

        foreground = Image.frombytes("L", (width, height), bytes(0 if value else 255 for value in visited))
        foreground = foreground.filter(ImageFilter.GaussianBlur(0.7))
        # Preserve any pre-existing partial alpha while applying the new mask.
        image.putalpha(ImageChops.darker(alpha, foreground))
        return _as_png(trim_alpha(image) if trim else image)
    except Exception:
        if image is not None:
            try:
                return _as_png(image)
            except Exception:
                pass
        try:
            return _as_png(Image.open(BytesIO(data)))
        except Exception:
            return data
