import asyncio
import base64
import json
import os
import random
import re
import time
from datetime import date, datetime, timezone
from io import BytesIO
from typing import Any

import httpx
from minio import Minio

TRAITS = ("boldness", "curiosity", "sociability", "playfulness", "independence", "patience")
ATTRS = ("ferocity", "speed", "size", "defense", "adaptability")
POSES = ("walk1", "walk2", "eat", "sleep")
SPECIES = {
    "cat": ("猫", "林地", "#f59e0b"), "dog": ("狗", "林地", "#b7791f"),
    "rabbit": ("兔子", "林地", "#f9a8d4"), "panda": ("熊猫", "竹林", "#374151"),
    "elephant": ("大象", "草原", "#9ca3af"), "giraffe": ("长颈鹿", "草原", "#d97706"),
    "lion": ("狮子", "草原", "#f59e0b"), "penguin": ("企鹅", "雪地", "#1f2937"),
    "bird": ("鸟", "雨林", "#38bdf8"), "turtle": ("乌龟", "水池", "#65a30d"),
    "fox": ("狐狸", "林地", "#ea580c"), "monkey": ("猴子", "雨林", "#92400e"),
    "tiger": ("老虎", "草原", "#f97316"), "zebra": ("斑马", "草原", "#475569"),
    "hippo": ("河马", "水池", "#a78bfa"), "kangaroo": ("袋鼠", "草原", "#a16207"),
    "peacock": ("孔雀", "林地", "#0d9488"), "deer": ("鹿", "林地", "#a16207"),
    "squirrel": ("松鼠", "林地", "#c2410c"), "raccoon": ("浣熊", "林地", "#64748b"),
    "bear": ("熊", "林地", "#78350f"), "wolf": ("狼", "林地", "#64748b"),
    "frog": ("青蛙", "水池", "#22c55e"), "duck": ("鸭子", "水池", "#eab308"),
    "fish": ("鱼", "水池", "#0ea5e9"), "butterfly": ("蝴蝶", "雨林", "#ec4899"),
    "snake": ("蛇", "雨林", "#16a34a"), "horse": ("马", "草原", "#92400e"),
    "sheep": ("羊", "草原", "#e5e7eb"), "pig": ("猪", "草原", "#fb7185"),
    "chicken": ("鸡", "草原", "#ef4444"), "owl": ("猫头鹰", "林地", "#7c2d12"),
}
NAME_A = ("小", "大", "圆", "暖", "闪", "软", "勇", "慢", "甜", "风")
NAME_B = ("豆", "团", "果", "云", "星", "芽", "宝", "卷", "米", "球")


def random_name() -> str:
    if random.random() < .35:
        x = random.choice(NAME_B)
        return x + x
    return random.choice(NAME_A) + random.choice(NAME_B)


def value_reason_map(raw: Any, keys: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    out = {}
    raw = raw if isinstance(raw, dict) else {}
    for key in keys:
        item = raw.get(key, 5)
        if isinstance(item, dict):
            value, reason = item.get("value", 5), str(item.get("reason", "视觉分析综合判断"))
        else:
            value, reason = item, "视觉分析综合判断"
        try: value = max(0.0, min(10.0, float(value)))
        except (TypeError, ValueError): value = 5.0
        out[key] = {"value": value, "reason": reason[:500]}
    return out


def now_values(values: dict[str, Any]) -> dict[str, float]:
    return {k: float(v.get("value", v) if isinstance(v, dict) else v) for k, v in values.items()}


def json_from_model(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    try: return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start: return json.loads(text[start:end + 1])
        raise


async def llm_json(messages: list[dict[str, Any]], model_env: str = "LLM_VISION_MODEL", timeout: float = 120) -> tuple[dict[str, Any], dict[str, Any]]:
    body = {"model": os.environ[model_env], "messages": messages, "response_format": {"type": "json_object"}}
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=timeout) as client:
        res = await client.post(os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions", headers={"Authorization": "Bearer " + os.environ["LLM_API_KEY"]}, json=body)
        res.raise_for_status()
        payload = res.json()
    content = payload["choices"][0]["message"]["content"]
    usage = payload.get("usage", {})
    usage["elapsed_seconds"] = round(time.monotonic() - started, 3)
    return json_from_model(content), usage


async def analyze_image(image: bytes, content_type: str, name: str, chosen_species: dict[str, str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    species_ids = ",".join(SPECIES)
    chosen_instruction = ""
    if chosen_species:
        chosen_instruction = f"""物种由用户指定为“{chosen_species['species_label']}”（代码值 {chosen_species['species']}），不要识别或更改物种。
只分析性格、属性、食性、栖息地和文字资料。默认栖息地为{chosen_species['default_habitat']}；预定义物种只有画面明显指向其他环境时才调整，自创物种按习性和画面选择最合适的栖息地。"""
    else:
        chosen_instruction = f"species 优先从 {species_ids} 选择，不认识才 custom。"
    prompt = f"""你是涂鸦动物园的视觉分析器。只分析图片和名字，不评画得好坏，不做准入判定。{chosen_instruction}
严格返回一个 JSON 对象：
{{"species":"白名单英文id或custom","species_label":"中文种类","habitat":"草原/竹林/水池/雪地/林地/雨林","diet":"食肉/食草/杂食","traits":{{"boldness":{{"value":0-10,"reason":"依据"}},"curiosity":{{}},"sociability":{{}},"playfulness":{{}},"independence":{{}},"patience":{{}}}},"attrs":{{"ferocity":{{}},"speed":{{}},"size":{{}},"defense":{{}},"adaptability":{{}}}},"backstory":"性格小传","voice":"说话风格","keeper_comment":"园长点评"}}。
每个 traits/attrs 项必须含 value 和 reason；依据需引用画面或名字特征。"""
    data_url = f"data:{content_type};base64,{base64.b64encode(image).decode()}"
    raw, usage = await llm_json([{"role": "system", "content": prompt}, {"role": "user", "content": [{"type": "text", "text": f"动物名字：{name}"}, {"type": "image_url", "image_url": {"url": data_url}}]}])
    if chosen_species:
        species = chosen_species["species"]
        default_label = chosen_species["species_label"]
        default_habitat = chosen_species["default_habitat"]
    else:
        species = str(raw.get("species", "custom")).lower()
        if species not in SPECIES: species = "custom"
        species_data = SPECIES.get(species)
        default_label = species_data[0] if species_data else str(raw.get("species_label") or "自创种类")[:80]
        default_habitat = species_data[1] if species_data else "林地"
    habitat = str(raw.get("habitat", default_habitat))
    if habitat not in ("草原", "竹林", "水池", "雪地", "林地", "雨林"): habitat = default_habitat
    diet = str(raw.get("diet", "杂食"))
    if diet not in ("食肉", "食草", "杂食"): diet = "杂食"
    label = default_label if chosen_species else str(raw.get("species_label") or default_label)[:80]
    return {"species": species, "species_label": label, "habitat": habitat, "diet": diet, "traits": value_reason_map(raw.get("traits"), TRAITS), "attrs": value_reason_map(raw.get("attrs"), ATTRS), "backstory": str(raw.get("backstory", ""))[:2000], "voice": str(raw.get("voice", ""))[:500], "keeper_comment": str(raw.get("keeper_comment", ""))[:1000]}, usage


def minio_client() -> Minio:
    endpoint = os.environ["MINIO_ENDPOINT"].replace("http://", "").replace("https://", "")
    return Minio(endpoint, access_key=os.environ["MINIO_ACCESS_KEY"], secret_key=os.environ["MINIO_SECRET_KEY"], secure=os.environ["MINIO_ENDPOINT"].startswith("https://"))


def put_object(key: str, data: bytes, content_type: str = "image/png") -> None:
    minio_client().put_object(os.environ["MINIO_BUCKET"], key, BytesIO(data), len(data), content_type=content_type)


def get_object(key: str) -> bytes:
    response = minio_client().get_object(os.environ["MINIO_BUCKET"], key)
    try: return response.read()
    finally:
        response.close(); response.release_conn()


def public_url(key: str) -> str:
    return "/img/" + os.environ["MINIO_BUCKET"] + "/" + key


async def generate_image(reference: bytes, prompt: str) -> bytes:
    files = [("image[]", ("reference.png", reference, "image/png"))]
    data = {"model": os.environ["IMAGE_MODEL"], "prompt": prompt, "size": "1024x1024"}
    async with httpx.AsyncClient(timeout=180) as client:
        response = await client.post(os.environ["IMAGE_BASE_URL"].rstrip("/") + "/images/edits", headers={"Authorization": "Bearer " + os.environ["IMAGE_API_KEY"]}, data=data, files=files)
        response.raise_for_status()
        first = response.json()["data"][0]
        if first.get("b64_json"): return base64.b64decode(first["b64_json"])
        image = await client.get(first["url"]); image.raise_for_status(); return image.content


POSE_PROMPTS = {
    "walk1": "Keep this exact hand-drawn animal, colors, face and transparent background. Only change pose: walking with left front leg forward, first animation step.",
    "walk2": "Keep this exact hand-drawn animal, colors, face and transparent background. Only change pose: walking with right front leg forward, second animation step.",
    "eat": "Keep this exact hand-drawn animal, colors, face and transparent background. Only change pose: eating with head lowered.",
    "sleep": "Keep this exact hand-drawn animal, colors, face and transparent background. Only change pose: curled up asleep, eyes closed.",
}


def render_prompt(name: str, persona: dict[str, Any], state: dict[str, Any] | None = None) -> str:
    traits = persona.get("traits_base", {})
    attrs = persona.get("attrs_base", {})
    return f"""你是涂鸦动物园里的动物{name}。你必须保持动物视角，用简短自然的中文行动。
出生性格（底色）：{json.dumps(traits, ensure_ascii=False)}
出生特性（底色）：{json.dumps(attrs, ensure_ascii=False)}
性格小传：{persona.get('backstory','')}
说话风格：{persona.get('voice','')}
当前感知摘要会告诉你漂移后的性格和状态；行动以当前值为准。你不能自行改数值。只从 move/play/sleep/interact/rest 中选择行动。"""


def state_default(habitat: str) -> dict[str, Any]:
    return {"habitat": habitat, "action": "rest", "position": {"x": random.randint(10, 90), "y": random.randint(10, 80)}, "state": {"satiety": 75.0, "energy": 80.0, "mood": 70.0, "vigilance": 20.0}, "updated_at": datetime.now(timezone.utc).isoformat()}


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


ENVIRONMENT_RULES = {
    "feed_main": ({"satiety": 30, "mood": 8, "vigilance": -5}, {"attrs": {"adaptability": .1}}),
    "feed_supplement": ({"satiety": 15, "mood": 3}, {}),
    "feed_wrong": ({"satiety": 5, "mood": -10, "energy": -5}, {"traits": {"patience": -.1}}),
    "sunny": ({"mood": 10, "energy": 6, "vigilance": -10}, {}),
    "bad_weather": ({"mood": -12, "energy": -8, "vigilance": 15}, {"attrs": {"defense": .1}, "traits": {"boldness": -.1}}),
    "sleep": ({"energy": 25, "vigilance": -15, "satiety": -5}, {}),
    "pet": ({"mood": 8, "vigilance": -8}, {}),
    "soothe": ({"mood": 8, "vigilance": -16}, {}),
    "call": ({"mood": 3, "vigilance": 3}, {}),
}

def apply_environment_state(state, kind, *, only=None):
    changes = {}
    for key, delta in ENVIRONMENT_RULES[kind][0].items():
        if only is not None and key not in only:
            continue
        old = float(state.get(key, 50))
        state[key] = clamp(old + delta, 0, 100)
        changes[key] = {"from": old, "to": state[key], "reason": kind}
    return changes


PAIR_RULES = {
    "play": ({"energy": -10, "mood": 14}, {"energy": -8, "mood": 12}, {"affinity": .07}, {"traits": {"boldness": .1}}, {"traits": {"boldness": .1}}),
    "chase_caught": ({"mood": 10, "energy": -12}, {"vigilance": 20, "mood": -14, "energy": -10}, {"affinity": -.08}, {"attrs": {"ferocity": .1}}, {"traits": {"boldness": -.2}}),
    "chase_escape": ({"mood": -6, "energy": -14}, {"vigilance": 12, "energy": -16}, {"affinity": -.04}, {}, {"traits": {"boldness": .2}, "attrs": {"speed": .1}}),
    "share_food": ({"satiety": -10, "mood": 6}, {"satiety": 20, "mood": 10}, {"trust": .1}, {"traits": {"sociability": .1}}, {}),
    "steal_food": ({"satiety": 15, "mood": 5}, {"satiety": -10, "mood": -12, "vigilance": 8}, {"trust": -.1}, {"attrs": {"ferocity": .1}}, {}),
    "soothe": ({"mood": 4}, {"vigilance": -16, "mood": 8}, {"trust": .08, "affinity": .06}, {"traits": {"patience": .1}}, {}),
    "conflict": ({"vigilance": 10, "energy": -5}, {"vigilance": 10, "mood": -6}, {"affinity": -.02}, {"traits": {"boldness": .1}}, {"traits": {"boldness": .1}}),
    "mentor": ({}, {"vigilance": -6, "mood": 5}, {"trust": .05}, {}, {"traits": {"patience": .1}}),
}
