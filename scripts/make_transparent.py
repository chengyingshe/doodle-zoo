#!/usr/bin/env python3
"""Batch-cut the zoo decor images to transparent PNGs.

Pipeline (decided 2026-11-30 after testing both routes):
- gpt-image-2 /images/edits gives a transparent PNG but invents an orange
  glow halo around the subject -> rejected.
- Local rembg u2netp (4.5MB model, runs in this VM) cuts the original
  subject cleanly with no halo; an alpha stretch [30,180] -> [0,255] then
  makes the watercolour subject fully solid, with a 0.6px blur for soft
  edges. BiRefNet-general-lite OOMs this VM even at 1024px.

Usage:
  make_transparent.py [--src DIR] [--out DIR] [name ...]
Defaults: src=public/scenes, out=/tmp/zoo-transparent. With no names,
processes all 14 decor-* overlays (habitat ground paintings, park map and
keeper portrait stay opaque on purpose).
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np
from PIL import Image, ImageFilter
from rembg import new_session, remove

DECOR = [
    "decor-apple-tree",
    "decor-banana-tree",
    "decor-bench",
    "decor-berry-bush",
    "decor-bridge",
    "decor-carrot-patch",
    "decor-feed-station",
    "decor-fish-pond",
    "decor-flowerbed",
    "decor-fountain",
    "decor-mushroom",
    "decor-nut-tree",
    "decor-sign",
    "decor-ticket",
]


def clean_alpha(img: Image.Image) -> Image.Image:
    a = np.array(img.getchannel("A")).astype(np.float32)
    stretched = np.clip((a - 30) * 255 / 150, 0, 255).astype(np.uint8)
    out = img.copy()
    out.putalpha(Image.fromarray(stretched).filter(ImageFilter.GaussianBlur(0.6)))
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", default="/home/hatch/workspace/doodle-zoo-deploy/public/scenes")
    parser.add_argument("--out", default="/tmp/zoo-transparent")
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    names = args.names or DECOR
    os.makedirs(args.out, exist_ok=True)
    session = new_session("u2netp")
    for name in names:
        src = os.path.join(args.src, name + ".png")
        dst = os.path.join(args.out, name + ".png")
        inp = Image.open(src).convert("RGB")
        inp.thumbnail((1024, 1024), Image.LANCZOS)
        cut = remove(inp, session=session)
        cut = clean_alpha(cut)
        cut.save(dst, optimize=True)
        alpha = np.array(cut.getchannel("A")).astype(np.float32)
        total = alpha.size
        print(
            f"{name}: {cut.size} {os.path.getsize(dst)//1024}KB "
            f"transparent={100*(alpha==0).sum()/total:.0f}% "
            f"opaque={100*(alpha==255).sum()/total:.0f}%"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
