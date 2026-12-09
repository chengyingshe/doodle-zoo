"""Immutable-at-runtime zoo gameplay configuration and content."""
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from world_harness.activity import ActivityDef

MAP_PATH = Path(__file__).parent / "world_map.json"
HABITAT_SECTOR = {"草原":"grassland", "竹林":"bamboo", "水池":"pond", "雪地":"snow", "林地":"forest", "雨林":"rainforest"}

@lru_cache(maxsize=1)
def world_map() -> dict[str, Any]:
    return json.loads(MAP_PATH.read_text(encoding="utf-8"))

GRID_OPTIONS = dict(address_aliases={"oasis:rest": "oasis:social", "oasis:activity": "oasis:social"},
                    default_sector="forest", reset_on_migration=("forageTarget",))

# DomainPack owns all zoo tuning values.  Keep these names stable: the
# fallback planner/control probe imports the module globals from this module.
ROUTING_NUMBERS = {"local_route_probability": .60, "visit_route_probability": .85}
RAIN_FORAGE_RULE = {"satiety_threshold": 35, "cooldown_seconds": 60, "window_seconds": 600}
# Durations are the existing decision quantum (36 game minutes); completion is
# still governed by the legacy arrival/cooldown rules in AnimalHarness.
# The explicit value documents the applicable quantum without inventing a new
# activity timer or changing the production call sites.
ACTIVITY_DURATIONS = {key: 36 for key in (
    "forage", "drink", "walk", "social", "rest", "sleep", "play", "groom",
    "scenic", "visit", "friend", "sunbathe", "shelter", "gather", "craft",
)}

ACTIVITY_LABELS = {"forage": "觅食", "drink": "饮水", "walk": "散步", "social": "社交", "rest": "休息", "sleep": "睡觉"}
INTENT_ICONS = {"forage": "🍎", "drink": "💧", "walk": "🐾", "social": "👋", "rest": "💤", "sleep": "💤", "play": "❤️", "yield": "↩️", "confront": "💢"}
ACTIVITY_LABELS.update({"scenic": "游览景点", "visit": "串门", "friend": "找朋友玩", "play": "玩耍", "sunbathe": "晒太阳", "groom": "梳理毛发"})
ACTIVITY_LABELS.update(shelter='躲雨', gather='采集', craft='加工')
INTENT_ICONS.update({key: "🐾" for key in ACTIVITY_LABELS if key not in INTENT_ICONS})
NEED_DEFAULTS = {"satiety": 75.0, "energy": 80.0, "mood": 70.0, "vigilance": 20.0}
NEED_BOUNDS = (0, 100)
NEED_DECAY = {
    'satiety': {'sleep': .4, 'move': 1.6, None: 1.2},
    'energy': {'move': 1.2, None: .8},
    'vigilance': {None: .3},
    'mood': (60, .5, .5, .25),
}
ACTIVITY_NUMBERS = dict(main_gain=20, other_gain=12, fallback_gain=5, drink_gain=6,
                        rest_gain=8, sleep_gain=14, completion_cooldown=600)
NEED_OVERRIDES = (('satiety', 35, 'forage'), ('energy', 25, 'rest'), ('mood', 35, 'drink'))
ENCOUNTER_NUMBERS = dict(fog_radius=1.5, radius=2.5, party_cooldown=5, cooldown=10,
                         friendly_threshold=.25, hostile_threshold=-.2, play=(.02, .015),
                         yield_=(.005, .005), confront=(-.015, -.01), display_seconds=12)
ENCOUNTER_NUMBERS['yield'] = ENCOUNTER_NUMBERS.pop('yield_')
PERSONA_FIELDS = ('species', 'species_label', 'diet', 'traits', 'attrs', 'traits_base',
                  'attrs_base', 'backstory', 'voice', 'keeper_comment')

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

RETENTION = 2000

NPC_NAMES = {1: '园长', 2: '饲养员阿禾', 3: '兽医小白'}

NPC_TEMPLATES = {
    'director_briefing': ('{text}',), 'director_comment': ('{text}',),
    'keeper_feed': ('阿禾给饿坏了的{target}端来一份{food}。',
                    '阿禾给{target}放下一份{food}：慢慢吃，不着急。',
                    '阿禾陪{target}吃了点{food}，叫它安心歇会儿。'),
    'vet_comfort': ('小白轻声陪着有点低落的{target}。',
                    '小白陪累了的{target}坐了一会儿。',
                    '小白给{target}留了一个安静歇脚的角落。'),
}

TEMPLATES = {
    'visit': (
        '{actor}来串了个门{company}。',
        '{actor}慢悠悠地来做客{company}。',
        '{actor}顺路来坐坐{company}。',
    ),
    'play': (
        '{actor}和{target}开心地玩了一会儿。',
        '{actor}和{target}凑在一块儿玩，热闹极了。',
        '{actor}拉上{target}一起玩耍。',
    ),
    'groom': (
        '{actor}把自己梳理得整整齐齐。',
        '{actor}停下来，慢慢梳理了一番。',
        '{actor}忙着打理自己，一点儿也不着急。',
    ),
    'steal_crop': (
        '{actor}悄悄尝了一口{food}。',
        '{actor}从菜园里偷尝了一点{food}。',
        '{actor}溜到菜园，尝了尝{food}。',
    ),
    'confront': (
        '{actor}和{target}拌了两句嘴。',
        '{actor}和{target}有点小别扭，各嘀咕了两句。',
        '{actor}和{target}碰面时闹了点小脾气。',
    ),
    'help_gather': (
        '有游客帮{actor}采来一份{item}。',
        '{actor}的背包里多了一份游客帮忙采的{item}。',
        '{actor}收到游客帮忙带来的{item}。',
    ),
    'craft_done': (
        '{actor}做出了{item}！{bonus}',
        '{actor}在工坊里完成了一份{item}。{bonus}',
        '工坊传来好消息：{actor}做好了{item}。{bonus}',
    ),
    'harvest_gift': (
        '{actor}收到菜园送来的{amount}份{food}。',
        '新收的{amount}份{food}进了{actor}的背包。',
        '菜园丰收啦，{actor}分到了{amount}份{food}。',
    ),
}


GROWTH_MAX_EXP = 18050
GROWTH_RULES = {'forage': (3, 15), 'social': (2, 10), 'fed': (4, 12),
         'pet': (1, 5), 'soothe': (1, 5), 'event': (5, 10),
         'signature': (1, 3), 'schedule': (6, 6)}

GROWTH_MAX_LEVEL = 20
GROWTH_STEP = 50
GROWTH_PRODUCTION = {'gather': 1, 'craft2': 2, 'craft3': 4}
GROWTH_SHARE = .4
GROWTH_TITLES = ((5, '小不点'), (10, '园中常客'), (15, '老居民'), (20, '园中明星'), (21, '传奇居民'))


def _activity_precondition(state, ctx):
    return isinstance(state, dict)


def _activity_destination(state, ctx):
    harness = ctx.get("harness") if isinstance(ctx, dict) else None
    if harness is None:
        return None
    return harness.destination(ctx.get("agent"), ctx.get("activity"), ctx.get("world", {}))


async def _activity_complete(state, ctx):
    harness = ctx.get("harness") if isinstance(ctx, dict) else None
    if harness is None:
        return []
    return await harness.complete_activity(ctx.get("agent"), ctx.get("activity"), ctx)


REQUIRED_ACTIVITY_KEYS = frozenset(ACTIVITY_DURATIONS)
REQUIRED_NUMERIC_KEYS = {
    "ROUTING_NUMBERS": frozenset(("local_route_probability", "visit_route_probability")),
    "RAIN_FORAGE_RULE": frozenset(("satiety_threshold", "cooldown_seconds", "window_seconds")),
}
REQUIRED_TEMPLATE_KEYS = frozenset((*TEMPLATES, *NPC_TEMPLATES))


class ZooPack:
    def activities(self):
        return [ActivityDef(key, preconditions=_activity_precondition,
                            destination=_activity_destination,
                            on_complete=_activity_complete,
                            duration=ACTIVITY_DURATIONS[key])
                for key in ACTIVITY_LABELS]

    def validate(self):
        required = REQUIRED_ACTIVITY_KEYS
        actual = {item.key for item in self.activities()}
        if actual != required:
            raise ValueError(f"activity configuration mismatch: {sorted(required ^ actual)}")
        for item in self.activities():
            if not callable(item.preconditions) or not callable(item.destination) or not callable(item.on_complete):
                raise ValueError(f"incomplete activity configuration: {item.key}")
            if item.duration is None:
                raise ValueError(f"missing activity duration: {item.key}")
        for name, values in (("ROUTING_NUMBERS", ROUTING_NUMBERS), ("RAIN_FORAGE_RULE", RAIN_FORAGE_RULE)):
            if REQUIRED_NUMERIC_KEYS[name] - values.keys() or any(values.get(key) is None for key in REQUIRED_NUMERIC_KEYS[name]):
                raise ValueError(f"missing numeric configuration: {name}")
        templates = self.event_templates()
        if REQUIRED_TEMPLATE_KEYS - templates.keys() or any(not key or not value for key, value in templates.items()):
            raise ValueError("missing event template configuration")
        return True

    def needs_config(self):
        return NEED_DECAY

    def environment_rules(self):
        return ENVIRONMENT_RULES

    def economy(self):
        from ..adapters import ZooEconomyAdapter
        return ZooEconomyAdapter()

    def event_templates(self):
        return {**TEMPLATES, **NPC_TEMPLATES}

    def world_map(self):
        return world_map()


ZOO_PACK = ZooPack()
ZOO_PACK.validate()
