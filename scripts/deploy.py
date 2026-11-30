#!/usr/bin/env python3
"""Deploy doodle-zoo to Vercel: inline the changed api/_lib.ts, reference the
other 21 files by SHA1+size (already uploaded in earlier deployments).

Usage: deploy.py
Prints the new deployment id and url.
"""
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.expanduser("~/workspace/doodle-zoo-deploy")
PROJECT_ID = "prj_xztiVAEr5bps2ylV5GJkdNOmBWVM"
TEAM_ID = "team_g8TtHHn4GdkXotKyLzkLzHF7"
CHANGED = ["api/_lib.ts", "api/generateFrames.ts", "src/App.tsx", "src/api.ts", "src/data.ts"]  # 2026-11-30: AI action frames (phase 3)
FILES = [
    "api/_lib.ts",
    "api/addKeeperPoints.ts",
    "api/admitAnimal.ts",
    "api/collectFood.ts",
    "api/generateFrames.ts",
    "api/image/[name].ts",
    "api/interactAnimal.ts",
    "api/listAnimals.ts",
    "api/pickApple.ts",
    "api/rateAnimal.ts",
    "api/reviewDrawing.ts",
    "api/state.ts",
    "index.html",
    "package.json",
    "tsconfig.json",
    "vercel.json",
    "vite.config.ts",
    "src/App.tsx",
    "src/DrawPad.tsx",
    "src/api.ts",
    "src/data.ts",
    "src/index.css",
    "src/main.tsx",
]


def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    entries = []
    for rel in FILES:
        full = os.path.join(ROOT, rel)
        size = os.path.getsize(full)
        if rel in CHANGED:
            with open(full, encoding="utf-8") as f:
                data = f.read()
            entries.append({"file": rel, "data": data, "encoding": "utf-8"})
            print(f"inline {rel} ({size} bytes)")
        else:
            entries.append({"file": rel, "sha": sha1_of(full), "size": size})
    args = {
        "teamId": TEAM_ID,
        "requestBody": {
            "name": "doodle-zoo",
            "project": PROJECT_ID,
            "target": "production",
            "files": entries,
        },
    }
    result = subprocess.run(
        ["/opt/hatch/bin/vercel", "call-tool", "--name", "create_deployment",
         "--arguments-json", json.dumps(args)],
        capture_output=True, text=True, timeout=300)
    print(result.stdout[-3000:])
    if result.returncode != 0:
        print(result.stderr[-2000:], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
