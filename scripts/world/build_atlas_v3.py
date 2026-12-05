#!/usr/bin/env python3
"""Deterministic shelf-packed tile atlases. Run with Pillow==11.3.0.

Original image canvas and alpha are preserved; rectangles are pixel coordinates.
One-pixel extruded gutters prevent adjacent sprite bleed with canvas filtering.
Published output is immutable: bump the directory version for content changes.
"""
import sys
from io import BytesIO
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from author_world import ROOT, ATLAS_DIR, build_world, immutable_write, json_bytes


def main():
    world = build_world()
    output = ROOT / 'frontend/public' / ATLAS_DIR
    index = {'version': 3, 'atlases': {}, 'tiles': {}}
    for kind, names in world['assets'].items():
        width = 2048
        x = y = shelf_height = 0
        tiles = {}
        images = []
        for name in sorted(names):
            image = Image.open(ROOT / 'public/tiles' / kind / f'{name}.png').convert('RGBA')
            w, h = image.size
            if x + w + 2 > width:
                x = 0
                y += shelf_height
                shelf_height = 0
            tiles[name] = {'x': x + 1, 'y': y + 1, 'width': w, 'height': h}
            images.append((image, x + 1, y + 1))
            x += w + 2
            shelf_height = max(shelf_height, h + 2)
        height = y + shelf_height
        atlas = Image.new('RGBA', (width, height))
        for image, x, y in images:
            w, h = image.size
            atlas.paste(image, (x, y))
            atlas.paste(image.crop((0, 0, w, 1)), (x, y - 1))
            atlas.paste(image.crop((0, h - 1, w, h)), (x, y + h))
            atlas.paste(image.crop((0, 0, 1, h)), (x - 1, y))
            atlas.paste(image.crop((w - 1, 0, w, h)), (x + w, y))
            for dx, dy, sx, sy in [(-1,-1,0,0),(w,-1,w-1,0),(-1,h,0,h-1),(w,h,w-1,h-1)]:
                atlas.putpixel((x + dx, y + dy), image.getpixel((sx, sy)))
        assets = {'width': width, 'height': height}
        for extension, options in [('webp', {'quality': 85, 'method': 6, 'exact': True}), ('png', {'optimize': True})]:
            buffer = BytesIO()
            atlas.save(buffer, format=extension.upper(), **options)
            content = buffer.getvalue()
            immutable_write(output / f'{kind}.{extension}', content)
            assets[extension] = f'/{output.name}/{kind}.{extension}'
            print(f'{kind}.{extension}: {len(content)} bytes, {width}x{height}, {len(tiles)} sprites')
        index['atlases'][kind] = assets
        index['tiles'][kind] = tiles
    immutable_write(output / 'atlas-index.json', json_bytes(index))


if __name__ == '__main__':
    main()
