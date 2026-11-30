#!/usr/bin/env python3
"""Backfill AI action frames for existing zoo animals (seeds + visitor tiger).

For each animal (non-plant): download its doodle, generate walk1/walk2/eat/sleep
via sub2api gpt-image-2 /images/edits (same prompts as api/generateFrames.ts),
upload each frame to Vercel Blob at animals/<id>-<pose>.png, and save the URLs
into the Supabase animals.frames jsonb column.

Usage: backfill_frames.py [--ids 1,2,3,10]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.request
import urllib.error

sys.path.insert(0, "/home/hatch/workspace/doodle-zoo-deploy/scripts")
from upload_transparent_blobs import fetch_blob_token  # noqa: E402

SUPABASE = ["python3", "/home/hatch/workspace/custom-connectors/custom.supabase/bin/supabase.py",
            "query", "ekskrxajsbqidhrfoakk"]
EDIT = ["python3", "/home/hatch/workspace/custom-connectors/custom.sub2api/bin/edit_image.py"]
BLOB_HOST = "4pigflb5l0wo2k6o.public.blob.vercel-storage.com"


def put_blob(token: str, blob_path: str, local_path: str) -> str:
    """PUT a file to Vercel Blob at an exact path (no random suffix)."""
    with open(local_path, "rb") as handle:
        body = handle.read()
    last_error = None
    for _attempt in range(1, 4):
        request = urllib.request.Request(
            f"https://blob.vercel-storage.com/{blob_path}",
            data=body, method="PUT")
        request.add_header("Authorization", f"Bearer {token}")
        request.add_header("Content-Type", "image/png")
        request.add_header("x-api-version", "7")
        request.add_header("x-add-random-suffix", "0")
        request.add_header("x-allow-overwrite", "1")
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                result = json.loads(response.read().decode())
            return result.get("url", "")
        except Exception as exc:  # IncompleteRead / RemoteDisconnected: VM->Vercel quirk, retry
            partial = getattr(exc, "partial", b"") or b""
            try:
                result = json.loads(partial.decode())
                if result.get("url"):
                    return result["url"]
            except Exception:
                pass
            last_error = exc
    raise RuntimeError(f"upload {blob_path} failed after 3 attempts: {last_error}") from last_error

PROMPTS = {
    "walk1": "Keep this exact hand-drawn animal character: the same drawing style, same colors, same body shape, same face and same transparent background. Only change the pose: the animal is walking, mid-stride with its left front leg forward and right back leg back.",
    "walk2": "Keep this exact hand-drawn animal character: the same drawing style, same colors, same body shape, same face and same transparent background. Only change the pose: the animal is walking, mid-stride with its right front leg forward and left back leg back (the other step of the walk cycle).",
    "eat": "Keep this exact hand-drawn animal character: the same drawing style, same colors, same body shape, same face and same transparent background. Only change the pose: the animal is eating, head lowered toward the ground, mouth open as if munching food.",
    "sleep": "Keep this exact hand-drawn animal character: the same drawing style, same colors, same body shape, same face and same transparent background. Only change the pose: the animal is sleeping, lying down curled up with its eyes closed, a small \"Z\" floating above its head.",
}
POSES = ["walk1", "walk2", "eat", "sleep"]


def sb_query(sql: str) -> list:
    r = subprocess.run(SUPABASE + [sql], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"supabase query failed: {r.stderr[:300]}")
    out = r.stdout.strip()
    return json.loads(out) if out else []


def download(url: str, path: str) -> None:
    # VM->Vercel urllib reads sometimes truncate (IncompleteRead); retry, then curl.
    last_error = None
    for _attempt in range(1, 4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 Muse/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(path, "wb") as f:
                f.write(resp.read())
            return
        except Exception as exc:
            last_error = exc
    r = subprocess.run(["curl", "-s", "-o", path, url], timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"download {url} failed: {last_error}")


def gen_pose(orig: str, pose: str, out: str) -> bool:
    for attempt in (1, 2):
        r = subprocess.run(EDIT + ["--image", orig, "--prompt", PROMPTS[pose],
                                   "--out", out, "--size", "1024x1024"],
                           capture_output=True, text=True, timeout=240)
        if r.returncode == 0:
            return True
        print(f"  {pose} attempt {attempt} failed: {(r.stderr or r.stdout)[-200:]}")
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", default="")
    args = ap.parse_args()
    wanted = {int(x) for x in args.ids.split(",") if x.strip()} if args.ids else None

    animals = sb_query(
        "SELECT id, name, image_url FROM animals "
        "WHERE custom_kind IS DISTINCT FROM 'plant' ORDER BY id;")
    if wanted:
        animals = [a for a in animals if a["id"] in wanted]
    print(f"backfilling {len(animals)} animals")
    token = fetch_blob_token()
    for a in animals:
        aid, name = a["id"], a["name"]
        orig = f"/tmp/backfill-{aid}-orig.png"
        download(a["image_url"], orig)
        print(f"[{aid}] {name}: generating 4 poses...")
        procs = {}
        for pose in POSES:
            out = f"/tmp/backfill-{aid}-{pose}.png"
            procs[pose] = subprocess.Popen(
                EDIT + ["--image", orig, "--prompt", PROMPTS[pose],
                        "--out", out, "--size", "1024x1024"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        frames: dict[str, str] = {}
        failed: list[str] = []
        for pose, p in procs.items():
            try:
                _, err = p.communicate(timeout=240)
                if p.returncode != 0:
                    raise RuntimeError(err[-200:])
            except Exception as e:
                print(f"  {pose} parallel run failed ({e}); retrying serially")
                if not gen_pose(orig, pose, f"/tmp/backfill-{aid}-{pose}.png"):
                    failed.append(pose)
                    continue
            url = put_blob(token, f"animals/{aid}-{pose}.png",
                           f"/tmp/backfill-{aid}-{pose}.png")
            frames[pose] = url
            print(f"  {pose} -> {url}")
        if failed:
            print(f"[{aid}] FAILED poses: {failed} (skipped, will retry later)")
            continue
        sql = ("UPDATE animals SET frames = '" + json.dumps(frames).replace("'", "''")
               + f"' WHERE id = {aid};")
        sb_query(sql)
        print(f"[{aid}] {name}: frames saved")
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
