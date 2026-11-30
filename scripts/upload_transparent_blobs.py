#!/usr/bin/env python3
"""Upload the transparent decor PNGs to Vercel Blob, same pathnames.

The BLOB_READ_WRITE_TOKEN is fetched in-process via the Vercel MCP
get_project_env tool and never printed, logged or stored. Only the public
Blob URLs and HTTP statuses are printed.

Usage: upload_transparent_blobs.py [name ...]
With no names, uploads the 9 transparent overlays.
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.error
import urllib.request

PROJECT_ID = "prj_xztiVAEr5bps2ylV5GJkdNOmBWVM"
TEAM_ID = "team_g8TtHHn4GdkXotKyLzkLzHF7"
ENV_ID = "y6oDxhbEqI73CeQu"  # BLOB_READ_WRITE_TOKEN (decided 2026-11-30)
SRC_DIR = "/tmp/zoo-transparent"

NAMES = [
    "decor-apple-tree",
    "decor-bench",
    "decor-bridge",
    "decor-feed-station",
    "decor-flowerbed",
    "decor-fountain",
    "decor-mushroom",
    "decor-sign",
    "decor-ticket",
]


def fetch_blob_token() -> str:
    args = {
        "idOrName": PROJECT_ID,
        "id": ENV_ID,
        "teamId": TEAM_ID,
    }
    result = subprocess.run(
        ["/opt/hatch/bin/vercel", "call-tool", "--name", "get_project_env",
         "--arguments-json", json.dumps(args)],
        capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(f"get_project_env failed: {result.stderr[-500:]}")
    payload = json.loads(result.stdout)
    # MCP wrapper: {ok, result: {content: [{text: '<json>'}]}, tool_name}
    node = payload.get("result", payload) if isinstance(payload, dict) else payload
    text = node
    if isinstance(node, dict) and "content" in node:
        text = "".join(c.get("text", "") for c in node["content"])
    data = json.loads(text) if isinstance(text, str) else text
    value = data.get("value") if isinstance(data, dict) else None
    if not value:
        # sometimes the value is nested under result.value
        value = (data.get("result") or {}).get("value") if isinstance(data, dict) else None
    if not value:
        raise RuntimeError("get_project_env returned no value")
    return value


def upload(token: str, name: str) -> str:
    path = f"{SRC_DIR}/{name}.png"
    with open(path, "rb") as handle:
        body = handle.read()
    last_error = None
    for attempt in range(1, 4):
        request = urllib.request.Request(
            f"https://blob.vercel-storage.com/scenes/{name}.png",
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
    raise RuntimeError(f"upload {name} failed after 3 attempts: {last_error}") from last_error


def main() -> int:
    names = sys.argv[1:] or NAMES
    token = fetch_blob_token()
    for name in names:
        url = upload(token, name)
        print(f"{name}: {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
