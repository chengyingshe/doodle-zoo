#!/usr/bin/env python3
"""Download the newest doodle-zoo DB JSON from Vercel Blob.

Reads the Blob token from /tmp/blob-token.json (written by the get_project_env
call) and never prints it. Saves the DB to the given output path and prints
only a summary.
Usage: fetch_zoo_db.py <output-path>
"""
import json
import sys
import urllib.request

TOKEN_FILE = "/tmp/blob-token.json"


def main(argv):
    out_path = argv[0]
    raw = json.load(open(TOKEN_FILE))
    token = json.loads(raw["result"]["content"][0]["text"])["result"]["value"]
    req = urllib.request.Request(
        "https://blob.vercel-storage.com/?prefix=db%2Fzoo&limit=1000")
    req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.load(resp)
    blobs = [b for b in data.get("blobs", [])
             if b["pathname"] == "db/zoo.json"
             or b["pathname"].startswith("db/zoo-")]
    blobs.sort(key=lambda b: b["uploadedAt"], reverse=True)
    if not blobs:
        print("no db blobs found", file=sys.stderr)
        return 1
    newest = blobs[0]
    print(f"newest blob: {newest['pathname']} uploadedAt={newest['uploadedAt']}")
    with urllib.request.urlopen(newest["url"], timeout=60) as resp:
        db = json.load(resp)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    print(f"animals: {len(db.get('animals', []))}")
    print(f"customSpecies: {len(db.get('customSpecies', []))}")
    print(f"devices: {len(db.get('devices', {}))}")
    print(f"keeperBoard entries: {len(db.get('keeperBoard', []))}")
    print(f"nextId: {db.get('nextId')} nextCustomId: {db.get('nextCustomId')}")
    print(f"saved to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
