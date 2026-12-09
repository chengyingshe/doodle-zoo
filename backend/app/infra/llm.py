"""Zoo image generation and compatibility import for model JSON requests."""
import base64
import os

import httpx
from world_harness.cognition.gateway import json_from_model, llm_json


async def generate_image(reference: bytes, prompt: str) -> bytes:
    files = [("image[]", ("reference.png", reference, "image/png"))]
    data = {"model": os.environ["IMAGE_MODEL"], "prompt": prompt, "size": "1024x1024"}
    async with httpx.AsyncClient(timeout=180) as client:
        response = await client.post(os.environ["IMAGE_BASE_URL"].rstrip("/") + "/images/edits", headers={"Authorization": "Bearer " + os.environ["IMAGE_API_KEY"]}, data=data, files=files)
        response.raise_for_status()
        first = response.json()["data"][0]
        if first.get("b64_json"): return base64.b64decode(first["b64_json"])
        image = await client.get(first["url"]); image.raise_for_status(); return image.content
