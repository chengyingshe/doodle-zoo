import asyncio
import json
import math
import os
import random
import traceback
import time
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from world_harness.cognition.adapters.agentscope import (
    Agent, AgentState, OpenAICredential, OpenAIChatModel, OpenAIMultiAgentFormatter,
)

from world_harness import registry as registry_engine
from world_harness.events import EventBus
from world_harness.decision import DecisionPolicy, NeedOverride
from world_harness.social import nearby, pairs
from world_harness.harness import Movement, NPCHarness, Settlement
from world_harness.rng import RngService
from world_harness.snapshot import RedisSnapshotStore
from world_harness.tick import TickContext, TickEngine

from ..domain import npc
from ..domain import interactions
from .domain_pack import (ACTIVITY_LABELS, INTENT_ICONS, NEED_DEFAULTS, NEED_DECAY,
                          NEED_BOUNDS, ZOO_PACK, ACTIVITY_NUMBERS, PERSONA_FIELDS, NEED_OVERRIDES,
                          ENCOUNTER_NUMBERS, ROUTING_NUMBERS, RAIN_FORAGE_RULE)
from .domain_pack.cognition import LLM_PLANNING, PLAN_PROMPT, REFLECTION_PROMPT, REFLECTION_DAILY_LIMIT
from .harness_snapshot import kernel_snapshot, zoo_snapshot
from .harness_clock import GAME_DAY_ZERO, GAME_EPOCH, game_date, game_time
from app.domain.core import clamp, render_prompt, state_default
from world_harness.cognition.gateway import LlmGateway, LlmUnavailable
from world_harness.cognition.planner import Planner, validate_plan
from world_harness.cognition.reflector import Reflector
from app.domain.weather import weather_for_date, season_for_date
from ..domain.behavior_overlay import overlay_plan, default_activity, shelter_tiles
from .runtime import sync_weather, read_world, signature_tick
from ..domain.events import execute_calendar
from ..domain.legacy import DIETS, DIET_FOODS, FOOD_LABEL, SOURCE_MAP, _ensure_and_refresh_sources, main_foods
from .geometry import (_grid, HABITAT_SECTOR, advance_movement, animal_sector, find_path,
                    interact_tiles, migrate_snapshot_state, random_tile_in_arena,
                    spawn_state, start_path, tiles_of_address, world_map, safe_destination, is_walkable)

def is_active(status):
    return status == "born"


SHANGHAI = ZoneInfo("Asia/Shanghai")
SCENIC_VISIT_ARENAS = [
    key for key in world_map()["addressTiles"]
    if key.rsplit(":", 1)[-1] in {"social", "activity"}
    and key.split(":", 1)[0] not in HABITAT_SECTOR.values()
]


def local_now() -> datetime:
    return datetime.now(SHANGHAI)


ZOO_POLICY = DecisionPolicy(NeedOverride(*rule) for rule in NEED_OVERRIDES)

PLAN_RNG = RngService(lambda domain, key: f'{key[0]}:{key[1]}')


def fallback_plan(traits: dict[str, Any] | None = None, *, animal: dict | None = None,
                  friends: list[dict] | None = None, day: str | None = None, aid: int = 0, rng_service=None) -> list[dict[str, Any]]:
    traits, animal, friends = traits or {}, animal or {}, friends or []
    rng = (rng_service or PLAN_RNG).stream("plan", (day or game_time()['day'], aid))
    def trait(name):
        value = traits.get(name, 5)
        return float(value.get("value", 5) if isinstance(value, dict) else value)
    sector = animal_sector(animal) or "forest"
    names = {r["id"]: r["name"] for r in world_map()["regions"]}
    plan_day = date.fromisoformat(day or game_time()['day'])
    weather, season = weather_for_date(plan_day), season_for_date(plan_day)
    seasonal = {'spring': {'meadow'}, 'summer': {'pond', 'waterfall-valley'},
                'autumn': {'forest', 'mushroom-forest'}, 'winter': {'snow'}}[season]
    scenic_pool = list(dict.fromkeys(SCENIC_VISIT_ARENAS + [
        key for key in world_map()['addressTiles']
        if key.split(':')[0] in seasonal and key.rsplit(':',1)[-1] in {'activity','social'}]))
    scenic = rng.choices(scenic_pool, [1.3 if key.split(':')[0] in seasonal else 1 for key in scenic_pool])[0]
    if weather == 'snow' and sector != 'snow' and rng.random() < .15:
        scenic = 'snow:activity'
    visit = rng.choice([s for s in HABITAT_SECTOR.values() if s != sector]) + ":activity"
    food = "寻找青草和果实" if animal.get("diet") == "食草" else "寻找喜欢的食物"
    leisure = rng.choices(["walk", "sunbathe", "groom", "play"],
                          [trait("curiosity") + (3 if animal.get("diet") == "食草" else 1),
                           (7 if sector in {"grassland", "snow"} else 2) * (1.1 if weather == 'sunny' else 1),
                           6 if sector in {"forest", "rainforest"} else 3, trait("playfulness") + 1])[0]
    friend = friends[rng.randrange(min(2, len(friends)))] if friends else None
    social_weight = trait('sociability') * (1.2 if weather == 'snow' and sector == 'snow' else 1)
    evening_social = rng.choices([True, False], [social_weight, max(0, 10-trait('sociability'))])[0] if weather == 'snow' and sector == 'snow' else trait('sociability') >= 4
    slots = [
        ("00:00", "sleep", "睡觉", {}), ("06:00", "drink", "晨起饮水", {}),
        ("07:00", "forage", food, {}), ("08:30", leisure, ACTIVITY_LABELS[leisure], {}),
        ("10:00", "scenic", f"去{names[scenic.split(':')[0]]}玩", {"address": scenic}),
        ("12:00", "rest", "午睡", {}), ("13:00", "groom", "梳理毛发", {}),
        ("14:00", "visit", f"去{names[visit.split(':')[0]]}串门", {"address": visit}),
        ("16:00", "friend" if friend else "play", f"找{friend['name']}玩" if friend else "寻找新玩伴", {"friendId": friend["id"]} if friend else {}),
        ("18:00", "forage", "傍晚觅食", {}),
        ("19:00", "social" if evening_social else "walk", "晚间社交" if evening_social else "晚间散步", {}),
        ("22:00", "sleep", "睡觉", {})]
    plan = []
    for i, (start, activity, label, extra) in enumerate(slots):
        end = (int(slots[i+1][0][:2])*60 + int(slots[i+1][0][3:]) - 1) if i+1 < len(slots) else 1439
        plan.append({"start": start, "end": f"{end//60:02d}:{end%60:02d}", "activity": activity, "label": label, **extra})
    plan_day = date.fromisoformat(day or game_time()['day'])
    plan = overlay_plan(plan, animal, weather_for_date(plan_day), season_for_date(plan_day))
    # Preserve all twelve boundaries and the concrete scenic/visit/friend slots.
    # R2 maps diligence to deterministic production capacity: diligent animals
    # receive an earlier fifth window, while every animal keeps two gather windows.
    eligible = [p for p in plan if p['activity'] in {
        'groom', 'play', 'walk', 'social', 'sunbathe'
    }]
    diligence = (trait('conscientiousness') + trait('curiosity')) / 2
    window_count = min(len(eligible), 4 if diligence >= 6 else 3)
    pattern = ('gather', 'craft', 'gather', 'craft', 'craft')
    for index, item in enumerate(eligible[:window_count]):
        activity = pattern[index]
        item.update(activity=activity, label='采集资源' if activity == 'gather' else '工坊加工')
    return plan


class AnimalHarness(NPCHarness):

    def __init__(self, pool, redis, *, snapshot_store=None, event_bus=None, tick_engine=None, rng_service=None, world_grid=None,
                 cognition_gateway=None):
        self.pool, self.redis = pool, redis
        self._grid = world_grid if world_grid is not None else _grid
        super().__init__(ZOO_PACK,
            snapshot_store if snapshot_store is not None else RedisSnapshotStore(
                redis, "world:snapshot", "world:deleted"),
            rng_service if rng_service is not None else PLAN_RNG,
            event_bus if event_bus is not None else EventBus(redis, "world:events"),
            tick_engine=tick_engine if tick_engine is not None else TickEngine(redis, "lock:world:snapshot"),
            interval=max(10.0, float(os.getenv("WORLD_DECISION_MINUTES", "3")) * 60),
            grid=self._grid,
            prepare=self._prepare_tick, decide=self._decide_tick,
            settlement=self._settlement_adapter(), reconcile=self._reconcile_versioned_mirror,
            movement=self._movement_adapter(), before_save=self._mirror_growth)
        self.agents: dict[int, Agent] = {}
        self.locks: dict[int, asyncio.Lock] = {}
        # Born-animal registry: metadata is immutable once born (written only
        # by the birth transaction), so the tick tracks births incrementally
        # instead of rescanning the update-bloated animals heap every tick.
        self._meta: dict[int, dict[str, Any]] = {}
        # Exp is monotonic and every DB writer also publishes to the snapshot
        # (tick awards via changed->own, API awards via announce), so the
        # snapshot merge can trust max(entry, cache) instead of rescanning.
        self._exp: dict[int, int] = {}
        self._pending_ids: set[int] = set()
        self._max_agent_id = 0
        self._gap_watch: dict[int, int] = {}
        self._registry_ready = False
        self.stop = asyncio.Event()
        self._daily_cognition_lock = asyncio.Lock()
        gateway = cognition_gateway if cognition_gateway is not None else LlmGateway(timeout=25, retries=0)
        self._planner = Planner(gateway, prompt=PLAN_PROMPT)
        self._reflector = Reflector(gateway, prompt=REFLECTION_PROMPT, max_per_day=REFLECTION_DAILY_LIMIT)
        credential = OpenAICredential(api_key=os.environ["LLM_API_KEY"], base_url=os.environ["LLM_BASE_URL"])
        self.model = OpenAIChatModel(credential=credential, model=os.environ["LLM_MODEL"], stream=False, formatter=OpenAIMultiAgentFormatter(), client_kwargs={"timeout": 90})

    async def restore(self):
        async with self.redis.lock('lock:world:snapshot', timeout=120, blocking_timeout=20):
            await self._restore_locked()

    async def _restore_locked(self):
        rows = await self.pool.fetch("""SELECT a.id,a.name,a.habitat,p.traits_base,p.attrs_base,p.traits_now,p.attrs_now,p.backstory,p.voice,p.rendered_prompt,s.state
          FROM animals a JOIN personas p ON p.animal_id=a.id LEFT JOIN agent_states s ON s.animal_id=a.id""")
        snapshot = await self.get_snapshot()
        for row in rows:
            await self.add_agent(dict(row))
            key = str(row["id"])
            if key not in snapshot:
                snapshot[key] = state_default(row["habitat"])
            own = snapshot[key]
            animal = {"habitat": row["habitat"]}
            await self.reconcile_habitat(int(row['id']), own, animal)
            if "tile" not in own:
                own.update(spawn_state(animal))
            else:
                migrate_snapshot_state(own, animal)
            advance_movement(own)
        from ..domain import workshop
        self._workshop_events = []
        self._workshop_snapshot = snapshot
        await self.reconcile_snapshot(snapshot)
        clock = game_time()
        batch = []
        await workshop.recover(self, snapshot, clock, observations=batch)
        await self.save_snapshot(snapshot)
        await interactions.flush(self.pool, self.redis, clock, batch)

    async def reconcile_habitat(self, aid: int, own: dict, animal: dict):
        """Repair movement before replacing habitat; never touch needs or relationships."""
        habitat = animal['habitat']
        migration_key = f'v1110:{aid}:{habitat}'
        moved = own.get('habitat') != habitat
        if aid in (115, 116) and not moved:
            recorded = await self.pool.fetchval(
                "SELECT EXISTS(SELECT 1 FROM animal_memories WHERE animal_id=$1 AND metadata->>'habitatMigration'=$2)",
                aid, migration_key)
            tile = own.get('tile', [-1, -1])
            x, y = map(int, tile)
            grid = world_map()['layers']['sector']
            moved = not recorded and (not (0 <= y < len(grid) and 0 <= x < len(grid[0])) or grid[y][x] != animal_sector(animal))
        if moved:
            async with self.pool.acquire() as conn, conn.transaction():
                await conn.execute('SELECT pg_advisory_xact_lock($1::bigint)', aid)
                from .adapters import append_memory_conn
                await append_memory_conn(conn, aid, f'搬到了{habitat}的新家', metadata={'habitatMigration': migration_key})
            own.update(spawn_state(animal))
            own.update(phase='acting', intent='rest', action='rest', phaseLabel=f'搬到了{habitat}的新家')
            if not own.get('crafting'):
                own.pop('workshopArrival', None)
            own.pop('forageTarget', None)
            own.pop('scheduleKey', None)
        own['habitat'] = habitat
        return moved

    async def add_agent(self, data: dict[str, Any]):
        aid = int(data.get("animal_id") or data["id"])
        state = None
        raw_state = data.get("state")
        if raw_state:
            try: state = AgentState.model_validate(dict(raw_state))
            except Exception: state = None
        prompt = data.get("rendered_prompt") or render_prompt(data.get("name", f"动物{aid}"), data)
        self.agents[aid] = Agent(name=data.get("name", f"动物{aid}"), system_prompt=prompt, model=self.model, state=state)
        self.locks.setdefault(aid, asyncio.Lock())

    async def snapshot_payload(self) -> dict[str, Any]:
        """HTTP adapter: metadata stays outside the animal-ID keyed Redis map."""
        animals = await self.get_snapshot()
        for own in animals.values():
            # Redis Lua cjson encodes empty arrays as objects. Keep the HTTP
            # route contract stable so frontend path.map never sees {}.
            if not isinstance(own.get("path"), list):
                own["path"] = []
            advance_movement(own)
        from ..domain.workshop import inventory, resource_state, CONFIG
        for own in animals.values():
            inventory(own)
        world = await read_world(self.pool, self.redis)
        raw = await self.redis.get('world:resources')
        world['npcs'] = npc.markers(game_time()['hhmm']) if 'npc' in globals() else []
        world.update(resources={p['id']: p for p in resource_state(json.loads(raw) if raw else [])}, workshop=CONFIG['workshop'])
        return {"animals": animals, "serverTime": datetime.now(timezone.utc).isoformat(), "gameTime": game_time(),
                "world": world}

    def _mirror_growth(self, snapshot: dict[str, Any]):
        from app.domain.growth import growth_fields
        for key, entry in snapshot.items():
            if not str(key).isdigit():
                continue
            aid = int(key)
            exp = max(int(entry.get('exp') or 0), self._exp.get(aid, 0))
            entry.update(growth_fields(exp))
            self._exp[aid] = exp

    async def publish(self, event: dict[str, Any]):
        if not isinstance(event.get("type"), str):
            event["type"] = str(event.get("action") or "world_event")
        await self._event_bus.publish(event)
        if event.get('id') and event.get('action') in {'visitor_feed','feed','visitor_pet','pet'}:
            await self.parrot_echo(event.get('target_id') or event.get('actor_id'), event['id'])
        if event.get("id"):
            try: await self.remember_event(event)
            except Exception as exc: print("memory capture failed:", type(exc).__name__, flush=True)

    async def persist_agent(self, aid: int, usage: dict[str, Any] | None = None):
        agent = self.agents.get(aid)
        state = json.loads(agent.state.model_dump_json()) if agent else {}
        await self.pool.execute("""INSERT INTO agent_states(animal_id,state,usage,updated_at) VALUES($1,$2::jsonb,$3::jsonb,now())
          ON CONFLICT(animal_id) DO UPDATE SET state=EXCLUDED.state,usage=agent_states.usage||EXCLUDED.usage,updated_at=now()""", aid, state, usage or {})

    async def write_event(self, actor_id: int | None, action: str, target_id: int | None = None, speech: str | None = None, delta: dict | None = None):
        row = await self.pool.fetchrow("INSERT INTO world_events(actor_id,action,target_id,speech,delta) VALUES($1,$2,$3,$4,$5::jsonb) RETURNING *", actor_id, action, target_id, speech, delta or {})
        event = dict(row); event["ts"] = event["ts"].isoformat()
        await self.publish(event)
        from ..domain.progression import award
        if action == 'self_forage' and (delta or {}).get('found'):
            await award(self, actor_id, 'forage', game_date())
        elif action == 'encounter_play':
            for aid in {actor_id, target_id} - {None}:
                await award(self, aid, 'social', game_date())
        return event

    async def parrot_echo(self, aid, source_event):
        from ..domain.species_behavior import species_key
        from app.domain.calendar import roll
        if not aid: return
        animal = await self.pool.fetchrow('SELECT species,species_label FROM animals WHERE id=$1', aid)
        day = game_date()
        if not animal or species_key(dict(animal)) != 'parrot' or roll(day, f'echo:{source_event}') % 100 >= 20: return
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext('world-calendar'))")
            count = await conn.fetchval("SELECT count(*) FROM world_events_calendar WHERE game_date=$1 AND event_type IN ('peacock_show','turtle_race','hummingbird_tour','parrot_echo')",day)
            if count >= 2: return
            clock=game_time();minute=int(clock['hhmm'][:2])*60+int(clock['hhmm'][3:])
            inserted=await conn.fetchval("INSERT INTO world_events_calendar(game_date,event_type,status,start_game_min,end_game_min,payload) VALUES($1,'parrot_echo','done',$2,$2,$3::jsonb) ON CONFLICT DO NOTHING RETURNING id",day,minute,{'animalId':aid,'sourceEvent':source_event})
            if not inserted: return
            from ..domain.events import event_memory
            await event_memory(conn,aid,inserted,'学着伙伴说了两句俏皮话')
        from ..domain.progression import award
        await award(self, aid, 'event', day)
        await self.publish({'type':'parrot_echo','actor_id':aid,'speech':'你好呀！你好呀！','bubbles':['你好呀！你好呀！','今天也要开心哦！']})

    async def remember_event(self, event: dict[str, Any]):
        action = str(event.get("action") or "")
        actor, target = event.get("actor_id"), event.get("target_id")
        participants = [int(x) for x in {actor, target} if x is not None]
        if action == "animal_born": participants = [r["id"] for r in await self.pool.fetch("SELECT id FROM animals WHERE birth_status='born'")]
        if not participants: return
        names = {r["id"]: r["name"] for r in await self.pool.fetch("SELECT id,name FROM animals WHERE id=ANY($1::bigint[])", participants)}
        delta = event.get("delta") or {}
        visitor = str(delta.get("nickname") or "一位游客")
        food = FOOD_LABEL.get(str(delta.get("foodId") or delta.get("food") or ""), str(delta.get("foodLabel") or "食物"))
        if action.startswith("encounter_") and float(delta.get("distance", float("inf"))) > 3: return
        if action == "play":
            snap = await self.get_snapshot()
            pair = [snap.get(str(aid)) for aid in (actor, target)]
            if not all(pair): return
            for own in pair: advance_movement(own)
            if math.dist(*(own.get("pos", own.get("tile", [0, 0])) for own in pair)) > 3: return
        if action in {"visitor_feed", "feed"}: text, importance = f"被{visitor}喂了{food}", 7
        elif action in {"visitor_soothe", "soothe"}: text, importance = f"被{visitor}轻声安抚了", 6
        elif action in {"visitor_call", "call"}: text, importance = f"听见{visitor}呼唤我的名字", 6
        elif action in {"visitor_pet", "pet"}: text, importance = f"被{visitor}温柔地抚摸了", 6
        elif action.startswith("rating") or action == "visitor_rate": text, importance = "收到了游客的新评分", 6
        elif action in {"play", "encounter_play"}: text, importance = "和伙伴玩了一会儿", 8
        elif action in {"encounter_yield", "encounter_confront"}: text, importance = f"与另一只动物相遇并{('退让' if 'yield' in action else '短暂对峙')}", 8
        elif action == "self_forage":
            text, importance = (str(delta.get("memoryText") or "在栖息地没找到什么吃的"), 4)
        elif action == "drink": text, importance = "去水边喝了水", 2
        elif action in {"rest", "sleep"}: text, importance = "在熟悉的休息点安静休息", 1
        elif action == "animal_born": text, importance = "注意到一位新伙伴来到园里", 6
        else: return
        for aid in participants:
            other = target if aid == actor else actor
            other_name = names.get(other, "伙伴")
            personal = text.replace("伙伴", other_name).replace("另一只动物", other_name)
            from .adapters import append_memory_conn
            async with self.pool.acquire() as conn, conn.transaction():
                await append_memory_conn(conn, aid, personal, importance=importance,
                                         metadata={"action": action, "otherId": other}, event_id=event["id"],
                                         happened_at=datetime.fromisoformat(event["ts"]) if isinstance(event.get("ts"), str) else event.get("ts"))
            if importance >= 5:
                # A significant memory can arrive after the daily fallback reflection. Replace
                # that stale fallback deterministically, without spending another LLM call.
                await self.pool.execute("""UPDATE animal_reflections SET
                  thought=$3, source='rules'
                  WHERE animal_id=$1 AND reflection_date=$2
                    AND (thought LIKE '%没有留下可供反思的新记忆%'
                      OR thought='今天很平静，想按自己的节奏探索园子。')""",
                  aid, local_now().date(), f"最近{personal}，心里还留着一点感觉。")

    async def generate_plan(self, aid: int, force: bool = False, clock: dict | None = None, *, use_model: bool = False) -> dict[str, Any]:
        today = game_date(clock)
        if not force:
            existing = await self.pool.fetchrow("SELECT plan,source,usage FROM daily_plans WHERE animal_id=$1 AND plan_date=$2", aid, today)
            if self._usable_plan(existing) and (not use_model or existing["usage"].get("modelAttempted")):
                return {"plan": existing["plan"], "source": existing["source"]}
        row = await self.pool.fetchrow("SELECT a.*,p.traits_now FROM animals a JOIN personas p ON p.animal_id=a.id WHERE a.id=$1", aid)
        if not row: return {"plan": [], "source": "rules"}
        friends = await self.pool.fetch("""SELECT a.id,a.name FROM relationships r JOIN animals a
          ON a.id=CASE WHEN r.a_id=$1 THEN r.b_id ELSE r.a_id END
          WHERE (r.a_id=$1 OR r.b_id=$1) AND a.birth_status='born' AND r.affinity>0
          ORDER BY r.affinity DESC,a.id LIMIT 2""", aid)
        plan = fallback_plan(dict(row["traits_now"]), animal=dict(row), friends=[dict(f) for f in friends], day=today.isoformat(), aid=aid, rng_service=getattr(self, "_rng", PLAN_RNG))
        source, usage = "rules", {"rulesVersion": "1.11.0"}
        options = dict(reference=plan, activities=ACTIVITY_LABELS, addresses=world_map()['addressTiles'],
                       friends={friend['id'] for friend in friends})
        # The same validation applies to both sources; preserve deterministic output fields unchanged.
        validate_plan(plan, **options)
        if use_model:
            usage["modelAttempted"] = True
            try:
                memories = await self.pool.fetch("""SELECT content FROM animal_memories WHERE animal_id=$1
                    ORDER BY happened_at DESC LIMIT 12""", aid)
                candidate, tokens = await self._planner.generate({
                    "day": today.isoformat(), "animal": {k: row[k] for k in ("name", "habitat", "traits_now")},
                    "weather": weather_for_date(today), "memories": [m['content'][:300] for m in memories],
                    "friends": [dict(friend) for friend in friends], "reference": plan,
                }, **options)
                plan = validate_plan(overlay_plan(candidate, dict(row), weather_for_date(today), season_for_date(today)), **options)
                source, usage = "llm", {**tokens, **usage}
            except (LlmUnavailable, ValueError):
                pass
        await self.pool.execute("""INSERT INTO daily_plans(animal_id,plan_date,plan,source,usage)
            VALUES($1,$2,$3::jsonb,$4,$5::jsonb)
            ON CONFLICT(animal_id,plan_date) DO UPDATE SET plan=EXCLUDED.plan,source=EXCLUDED.source,
                usage=EXCLUDED.usage,updated_at=now()
            WHERE $6 OR (($7 OR NOT daily_plans.usage @> '{"rulesVersion":"1.11.0"}'::jsonb)
                AND NOT daily_plans.usage @> '{"modelAttempted":true}'::jsonb)""",
            aid, today, plan, source, usage, force, use_model)
        return {"plan": plan, "source": source}

    @staticmethod
    def _usable_plan(row):
        return (row is not None and len(row['plan'] or ()) == 12
                and row['usage'].get('rulesVersion') == '1.11.0')

    async def ensure_daily_plans(self, clock=None):
        clock = clock or game_time()
        rows = await self.pool.fetch("""SELECT a.id FROM animals a
            WHERE a.birth_status='born' AND NOT EXISTS (
                SELECT 1 FROM daily_plans p WHERE p.animal_id=a.id AND p.plan_date=$1
                AND jsonb_array_length(p.plan)=12 AND p.usage @> '{"rulesVersion":"1.11.0"}'::jsonb)
            ORDER BY a.id""", game_date(clock))
        for row in rows:
            await self.generate_plan(row['id'], clock=clock)

    async def run_daily_cognition(self):
        if self._daily_cognition_lock.locked():
            return
        async with self._daily_cognition_lock:
            clock = game_time()
            await self.ensure_daily_plans(clock)
            ids = await self.pool.fetch("SELECT id FROM animals WHERE birth_status='born' ORDER BY id")
            for row in ids:
                if LLM_PLANNING:
                    await self.generate_plan(row['id'], clock=clock, use_model=True)
                await self.reflect(row['id'])

    async def reflect(self, aid: int, force: bool = False) -> dict[str, Any]:
        # A real-day budget, including concurrent scheduler/startup/manual calls.
        # Hold the per-animal advisory lock on the same connection as all SQL;
        # waiting calls must not exhaust the pool while the winner needs it.
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext('animal-reflection'), $1::int)", aid)
            result = await self._reflect_once(aid, conn, local_now().date())
        # Commit the daily budget before the best-effort Redis mood update.
        # A cache outage must not roll back the record and spend another LLM call.
        mood_delta = result.pop("_apply_mood_delta", None)
        if mood_delta is not None:
            try:
                snapshot = await self.get_snapshot()
                if str(aid) in snapshot:
                    state = snapshot[str(aid)].setdefault("state", {})
                    state["mood"] = clamp(float(state.get("mood", 70)) + mood_delta, 0, 100)
                    await self.save_snapshot(snapshot)
            except Exception as exc:
                print("reflection mood cache update failed:", type(exc).__name__, flush=True)
        return result

    async def _reflect_once(self, aid: int, conn, today: date) -> dict[str, Any]:
        old = await conn.fetchrow("SELECT * FROM animal_reflections WHERE animal_id=$1 AND reflection_date=$2", aid, today)
        if old:
            fallback = "没有留下可供反思的新记忆" in old["thought"] or old["thought"] == "今天很平静，想按自己的节奏探索园子。"
            if fallback:
                memory = await conn.fetchrow("SELECT content FROM animal_memories WHERE animal_id=$1 AND importance>=5 ORDER BY happened_at DESC LIMIT 1", aid)
                if memory:
                    thought = f"最近{memory['content']}，心里还留着一点感觉。"
                    await conn.execute("UPDATE animal_reflections SET thought=$3 WHERE animal_id=$1 AND reflection_date=$2", aid, today, thought)
                    return {**dict(old), "thought": thought}
            return dict(old)
        animal = await conn.fetchrow("SELECT a.name,p.traits_now,p.backstory FROM animals a JOIN personas p ON p.animal_id=a.id WHERE a.id=$1", aid)
        memories = await conn.fetch("SELECT content,importance,metadata,happened_at FROM animal_memories WHERE animal_id=$1 AND happened_at>=now()-interval '24 hours' ORDER BY happened_at DESC LIMIT 20", aid)
        rels = await conn.fetch("""SELECT r.*,a.name other_name,a.id other_id FROM relationships r JOIN animals a ON a.id=CASE WHEN r.a_id=$1 THEN r.b_id ELSE r.a_id END WHERE r.a_id=$1 OR r.b_id=$1 ORDER BY r.last_interaction_at DESC NULLS LAST LIMIT 6""", aid)
        thought, target_id, impression, affinity_delta, mood_delta, source, usage = "今天很平静，想按自己的节奏探索园子。", None, "", 0.0, 0.0, "rules", {}
        if memories:
            thought = f"最近{memories[0]['content']}，心里还留着一点感觉。"
        try:
            result, usage = await self._reflector.reflect(animal, memories, rels, thought=thought, attempts_today=0)
            thought, target_id, impression = result.thought, result.target_id, result.impression
            affinity_delta, mood_delta, source = result.affinity_delta, result.mood_delta, "llm"
        except LlmUnavailable:
            pass
        await conn.execute("""INSERT INTO animal_reflections(animal_id,reflection_date,thought,target_id,impression,affinity_delta,mood_delta,source,usage)
          VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9::jsonb) ON CONFLICT(animal_id,reflection_date) DO NOTHING""", aid,today,thought,target_id,impression,affinity_delta,mood_delta,source,usage)
        if target_id:
            a,b=sorted((aid,target_id))
            await conn.execute("UPDATE relationships SET affinity=LEAST(1,GREATEST(-1,affinity+$3)),summary=CASE WHEN $4='' THEN summary ELSE $4 END WHERE a_id=$1 AND b_id=$2",a,b,affinity_delta,impression)
        return {"thought":thought,"source":source,"_apply_mood_delta":mood_delta}

    def current_activity(self, plan: list[dict[str, Any]]) -> str:
        hm = game_time()["hhmm"]
        for item in plan:
            if str(item.get("start","00:00")) <= hm <= str(item.get("end","23:59")):
                return str(item.get("activity","walk"))
        return "walk"

    @staticmethod
    def choose_activity(agent, plan=None, world=None) -> str:
        # Accept the legacy simulator's two-argument (plan, state) probe while
        # retaining the world-harness three-argument hook contract.
        if world is None:
            agent, plan, world = plan, agent, {}
        return ZOO_POLICY.choose(agent, plan, world)

    def destination(self, agent, activity, world) -> list | None:
        own, aid, animal = agent
        goals, world['target'] = self.destination_tiles(activity, own, world['snapshot'], aid, animal)
        return goals

    def destination_tiles(self, activity: str, own: dict[str, Any], snapshot: dict[str, Any], aid: int, animal: dict[str, Any]) -> tuple[list[list[int]], int|None]:
        sector = animal_sector({**animal, "habitat": own.get("habitat", "林地")}) or "forest"
        target_id = None
        item = own.get("scheduleItem") or {}
        if activity == 'shelter':
            goals = shelter_tiles(animal, own.get('pos', own.get('tile', [0, 0])))
        elif activity in {"scenic", "visit", "sunbathe"} and item.get("address"):
            goals = tiles_of_address(item["address"])
        elif activity == "friend" and str(item.get("friendId")) in snapshot:
            target_id = int(item["friendId"])
            target = snapshot[str(target_id)]
            x, y = target.get("pos", target.get("tile", [0, 0]))
            goals = [[round(x)+dx, round(y)+dy] for dx in range(-2,3) for dy in range(-2,3) if dx*dx+dy*dy <= 4]
        elif activity == "drink":
            goals = tiles_of_address(f"{sector}:drink")
            if not goals:
                drinks = [tiles for key, tiles in world_map()["addressTiles"].items() if key.endswith(":drink") and tiles]
                pos = own.get("pos", own.get("tile", [0, 0]))
                goals = min(drinks, key=lambda tiles: min(math.dist(pos, tile) for tile in tiles), default=[])
        elif activity in {"rest", "sleep"}: goals = tiles_of_address(f"{sector}:rest")
        elif activity == "social":
            peers = [(int(k),v) for k,v in snapshot.items() if str(k).isdigit() and int(k) != aid]
            if peers:
                pos = own.get("pos", own.get("tile", [0,0]))
                target_id,target = min(peers, key=lambda kv: math.dist(pos, kv[1].get("pos", kv[1].get("tile", [0,0]))))
                goals = [target.get("tile", [0,0])]
            else: goals = tiles_of_address(f"{sector}:activity")
        else:
            roll = random.random()
            if own.get('weather') == 'fog' or roll < ROUTING_NUMBERS['local_route_probability']:
                address = f"{sector}:activity"
            elif roll < ROUTING_NUMBERS['visit_route_probability']:
                visit = random.choice([s for s in HABITAT_SECTOR.values() if s != sector])
                address = f"{visit}:activity"
            else:
                address = random.choice(SCENIC_VISIT_ARENAS) if SCENIC_VISIT_ARENAS else f"{sector}:activity"
            goals = tiles_of_address(address)
        goals = [t for t in goals if safe_destination(t) and is_walkable(*t, animal)]
        # Pick an actual arena point instead of stopping at its closest boundary.
        if goals and activity not in {"drink", "friend", "social"}: goals = [random.choice(goals)]
        return goals, target_id

    async def forage_destination(self, own: dict[str, Any], animal: dict[str, Any]) -> tuple[list[list[int]], str]:
        sector = animal_sector({**animal, "habitat": own.get("habitat", "林地")}) or "forest"
        candidates = [(sid, obj) for sid, obj in world_map()["objects"].items()
                      if obj.get("sourceId") and (tiles_of_address(f"{sector}:forage:{obj['type']}") or
                      any(world_map()["layers"]["sector"][t[1]][t[0]] == sector for t in obj["tiles"]))]
        async with self.pool.acquire() as conn, conn.transaction():
            await _ensure_and_refresh_sources(conn)
            stocks = {r["id"]: int(r["stock"]) for r in await conn.fetch("SELECT id,stock FROM sources")}
        # Expansion sources follow existing habitat/diet/stock checks. Choose
        # only a nearer local option; no additional draw from the tick RNG.
        new_sources = world_map().get('foodSources', [])
        expansion = {f['id'] for f in new_sources if animal.get('habitat') in f['habitats']}
        if new_sources:
            new_ids = {f['id'] for f in new_sources}
            candidates = [pair for pair in candidates if pair[0] not in new_ids]
        mains = main_foods(animal) if 'main_foods' in globals() else (animal.get('custom_foods') or (DIET_FOODS.get(animal.get('diet'), []) if animal.get('species') == 'custom' else DIETS.get(animal.get('species'), [])))
        preferred = [item for item in candidates if stocks.get(item[0],0) >= 1 and SOURCE_MAP.get(item[0],{}).get("food") in mains]
        available = [item for item in candidates if stocks.get(item[0],0) >= 1]
        # The old source choice is untouched when no reachable mature crop exists.
        from ..domain.planting import forage_sources
        async with self.pool.acquire() as conn:
            gardens = await forage_sources(conn, animal)
        gardens = [g for g in gardens if g['food'] in mains and g['interactTiles']
                   and find_path(own.get('tile', [0, 0]), g['interactTiles'], animal)]
        ordinary = preferred or available or candidates
        if sector == 'oasis' and not ordinary:
            ordinary = [(sid, obj) for sid, obj in world_map()['objects'].items()
                        if obj.get('sourceId') and SOURCE_MAP[sid]['food'] in mains and stocks.get(sid, 0) > 0]
        if expansion:
            origin = own.get('pos') or own['tile']
            def distance(sid):
                return min((math.dist(origin, tile) for tile in interact_tiles(sid)), default=math.inf)
            closer = sorted((sid for sid in expansion if stocks.get(sid, 0) > 0 and SOURCE_MAP[sid]['food'] in mains),
                            key=lambda sid: (distance(sid), sid))
            if closer and distance(closer[0]) < min((distance(sid) for sid, _ in preferred), default=math.inf):
                sid = closer[0]
                if own['tile'] in interact_tiles(sid) or find_path(own['tile'], interact_tiles(sid), animal):
                    ordinary = [(sid, world_map()['objects'][sid])]

        if gardens:
            choices = [(sid, interact_tiles(sid)) for sid, _ in ordinary]
            choices += [(g['id'], g['interactTiles']) for g in gardens]
            source_id, goals = random.choices(choices, weights=[1.0]*len(ordinary)+[.3]*len(gardens))[0]
            return goals, source_id
        source_id, _obj = random.choice(ordinary)
        return interact_tiles(source_id), source_id

    async def complete_activity(self, agent, activity, ctx) -> list:
        aid, own, animal = agent
        await self._settle_activity(aid, own, activity, animal, ctx)
        return []  # The existing settlement publishes and appends observations itself.

    async def _settle_activity(self, aid, own, activity, animal, observations=None):
        state=own.setdefault("state",{}); event_action=activity; delta: dict[str, Any] = {"source":"autonomous"}
        if activity=="forage":
            source_id = own.get("forageTarget"); source = SOURCE_MAP.get(source_id or ""); ate = False
            if source_id and source_id.startswith('garden:'):
                from ..domain.planting import animal_eat, CROPS
                async with self.pool.acquire() as conn, conn.transaction():
                    eaten = await animal_eat(conn, int(source_id.split(':')[1]), aid)
                    if eaten:
                        ate = True
                        source = {'food': eaten['food'], 'label': CROPS[eaten['food']]['label']}
                        from .adapters import append_memory_conn
                        await append_memory_conn(conn, aid, eaten['memory']['text'], metadata={'gardenPlot': int(source_id.split(':')[1])})
                if eaten and observations is not None:
                    from ..domain.interactions import observation
                    observations.append(observation('steal_crop', aid, own, food=source['label'],
                                                    plot_id=int(source_id.split(':')[1])))
            elif source:
                async with self.pool.acquire() as conn, conn.transaction():
                    await _ensure_and_refresh_sources(conn)
                    row = await conn.fetchrow("SELECT stock FROM sources WHERE id=$1 FOR UPDATE", source_id)
                    if row and row["stock"] >= 1:
                        await conn.execute("UPDATE sources SET stock=stock-1,updated_at=$2 WHERE id=$1", source_id, int(datetime.now(timezone.utc).timestamp()*1000)); ate=True
            if not ate:
                from ..domain import workshop
                if await workshop.consume(self, aid, own, 1):
                    own['phaseLabel'] = '😋 吃了背包里的食物'
                    return
            before=float(state.get("satiety", NEED_DEFAULTS["satiety"])); food = source["food"] if source else ""
            mains = main_foods(animal) if 'main_foods' in globals() else (animal.get('custom_foods') or (DIET_FOODS.get(animal.get('diet'), []) if animal.get('species') == 'custom' else DIETS.get(animal.get('species'), [])))
            gain=ACTIVITY_NUMBERS["main_gain"] if ate and food in mains else ACTIVITY_NUMBERS["other_gain"] if ate else ACTIVITY_NUMBERS["fallback_gain"]; state["satiety"]=clamp(before+gain,*NEED_BOUNDS); event_action="self_forage"
            source_label = source["label"] if source else "采集点"; food_label=FOOD_LABEL.get(food,"食物")
            memory = f"在{source_label}吃到了{food_label}，肚子舒服多了" if ate else f"去了{source_label}，但没找到什么吃的"
            delta.update({"sourceId":source_id,"food":food,"foodLabel":food_label,"satietyBefore":before,"satietyAfter":state["satiety"],"found":ate,"memoryText":memory})
            own["phaseLabel"]="😋 吃饱了" if ate else "🍂 没找到吃的"
        elif activity=="drink":
            state["mood"]=clamp(float(state.get("mood", NEED_DEFAULTS["mood"]))+ACTIVITY_NUMBERS["drink_gain"],*NEED_BOUNDS); own["phaseLabel"]="💧 喝过水了"
        elif activity in {"rest","sleep"}:
            state["energy"]=clamp(float(state.get("energy", NEED_DEFAULTS["energy"]))+ACTIVITY_NUMBERS[activity+"_gain"],*NEED_BOUNDS); own["phaseLabel"]="💤 休息中"
        else: return
        delta["state"] = state
        await self.write_event(aid,event_action,delta=delta)

    def _movement_adapter(self):
        return Movement(
            lambda: self.redis.lock("lock:world:snapshot", timeout=30, blocking_timeout=20),
            self._moving_agents,
            getattr(self, "_grid", _grid).advance_movement,
            lambda: ([], [], time.time() * 1000), self._register_arrival,
            self._finish_movement, self._publish_movement,
        )

    async def _reconcile_versioned_mirror(self, snapshot):
        from ..domain import workshop
        async with self.pool.acquire() as conn, conn.transaction():
            await workshop.reconcile(conn, snapshot)

    async def _moving_agents(self, moving_ids):
        return {row["id"]: dict(row) for row in await self.pool.fetch(
            "SELECT id,species,diet,custom_foods,habitat FROM animals WHERE id=ANY($1::bigint[]) AND birth_status='born'",
            moving_ids,
        )}

    async def _register_arrival(self, aid, own, animal, snapshot, ctx):
        from ..domain import workshop
        batch, craft_arrivals, arrival_ms = ctx
        settled = 0
        activity = str(own.get("intent") or "")
        own["phase"] = "acting"
        own["action"] = "sleep" if activity == "sleep" else ("eat" if activity == "forage" else "rest")
        own["phaseLabel"] = ("🍎 吃饭中" if activity == "forage" else "💧 喝水中" if activity == "drink"
                             else "💤 休息中" if activity in {"rest", "sleep"} else ACTIVITY_LABELS.get(activity, activity))
        if activity == 'craft' and not own.get('crafting') and own.get('workshopArrival') is None:
            tile = workshop.nearest_walkable(workshop.CONFIG['workshop']['tile'], animal)
            if tile and math.dist(own.get('pos') or own['tile'], tile) < 1:
                own['workshopArrival'] = arrival_ms
                craft_arrivals.append(str(aid))
        if activity in {"forage", "drink", "rest", "sleep"}:
            await self.complete_activity((aid, own, animal), activity, batch)
            last = own.get("completedIntentAt") or {}
            last[activity] = datetime.now(timezone.utc).timestamp()
            own["completedIntentAt"] = last
            settled = 1
        elif activity in {"visit", "friend", "social", "groom"}:
            interactions.arrived(batch, aid, own, activity, snapshot)
        own["updated_at"] = datetime.now(timezone.utc).isoformat()
        return settled

    async def _finish_movement(self, snapshot, ctx):
        from ..domain import workshop
        _, craft_arrivals, _ = ctx
        if craft_arrivals:
            # Apply decision-tick FIFO and capacity to the whole movement batch.
            assignments, queue = workshop.station_assignment(snapshot)
            for key in craft_arrivals:
                if key not in assignments and key not in queue:
                    snapshot[key].pop('workshopArrival', None)

    async def _publish_movement(self, ctx):
        batch, _, _ = ctx
        if batch:
            await interactions.flush(self.pool, self.redis, game_time(), batch)

    async def process_encounters(self, snapshot: dict[str, Any], observations=None):
        for aid, bid in pairs(int(k) for k in snapshot if str(k).isdigit()):
            await self.on_encounter((aid, snapshot[str(aid)]), (bid, snapshot[str(bid)]), observations)

    async def on_encounter(self, a, b, ctx) -> list:
        aid, wa = a
        bid, wb = b
        observations = ctx
        if any(w.get('_migrationTick') or w.get('action') == 'sleep' or w.get('intent') == 'sleep' for w in (wa, wb)):
            return []
        pa, pb = wa.get("pos", wa.get("tile", [0,0])), wb.get("pos", wb.get("tile", [0,0]))
        encounter_radius = ENCOUNTER_NUMBERS['fog_radius'] if any(w.get('weather') == 'fog' for w in (wa, wb)) else ENCOUNTER_NUMBERS['radius']
        if not nearby(pa, pb, encounter_radius): return []
        a,b=sorted((aid,bid)); rel=await self.pool.fetchrow("SELECT * FROM relationships WHERE a_id=$1 AND b_id=$2 AND (last_interaction_at IS NULL OR last_interaction_at<now()-($3 * interval '1 minute'))",a,b,ENCOUNTER_NUMBERS['party_cooldown'] if wa.get('calendarEventType') == 'plaza_party' and wa.get('calendarEvent')==wb.get('calendarEvent') else ENCOUNTER_NUMBERS['cooldown'])
        if not rel: return []
        kind=str(rel["kind"]); affinity=float(rel["affinity"]); trust=float(rel["trust"])
        if kind in {"亲近","玩伴"} or affinity>ENCOUNTER_NUMBERS["friendly_threshold"]: interaction,icon,da,dt="encounter_play","❤️",*ENCOUNTER_NUMBERS["play"]
        elif kind=="敬畏": interaction,icon,da,dt="encounter_yield","↩️",*ENCOUNTER_NUMBERS["yield"]
        elif kind in {"较劲","捕食本能"} or affinity<ENCOUNTER_NUMBERS["hostile_threshold"]: interaction,icon,da,dt="encounter_confront","💢",*ENCOUNTER_NUMBERS["confront"]
        else: return []
        for world in (wa,wb): world["interaction"]={"type":interaction,"icon":icon,"until":(datetime.now(timezone.utc).timestamp()+ENCOUNTER_NUMBERS["display_seconds"])}; world["intentIcon"]=icon
        if interaction=="encounter_yield":
            # Movement remains path-authoritative; the next decision chooses a safe tile.
            wa["intent"] = "walk"; wa["path"] = []
            if not wa.get('crafting'):
                wa.pop('workshopArrival', None)
        updated=await self.pool.fetchrow("UPDATE relationships SET affinity=LEAST(1,GREATEST(-1,affinity+$3)),trust=LEAST(1,GREATEST(0,trust+$4)),last_interaction_at=now() WHERE a_id=$1 AND b_id=$2 RETURNING affinity,trust",a,b,da,dt)
        await self.write_event(aid,interaction,bid,delta={"distance": math.dist(pa, pb), "relationship":{"affinity":da,"trust":dt,"after":{"affinity":updated["affinity"],"trust":updated["trust"]}}})
        if observations is not None and interaction in {'encounter_play', 'encounter_confront'}:
            observations.append(interactions.observation(
                interaction.removeprefix('encounter_'), aid, wa, target=bid,
                delta=float(updated['affinity']) - affinity))
        return []

    async def _ensure_registry(self):
        if self._registry_ready:
            return
        registry = await self.pool.fetch("SELECT id,birth_status FROM animals")
        registry_engine.initialize(self, registry, is_active, "birth_status")
        self._meta = {r["id"]: dict(r) for r in await self.pool.fetch(
            "SELECT id,name,species,species_label,diet,custom_foods,habitat,nocturnal,created_at FROM animals WHERE birth_status='born'")}
        self._exp = {r["id"]: int(r["exp"]) for r in await self.pool.fetch(
            "SELECT id,exp FROM animals WHERE birth_status='born'")}
        self._registry_ready = True

    async def _refresh_registry(self):
        candidates: list[int] = []
        # New born rows above the high-water mark, via the born-id partial
        # index. Still-queued ids below the top become gap-watch entries;
        # queued ids above it are caught here when they flip to born.
        new_rows = await self.pool.fetch(
            "SELECT id FROM animals WHERE birth_status='born' AND id>$1 ORDER BY id", self._max_agent_id)
        registry_engine.track_new(self, candidates, new_rows)
        # Ids allocated but still uncommitted when the mark passed them.
        if self._gap_watch:
            found = {r["id"]: r["birth_status"] for r in await self.pool.fetch(
                "SELECT id,birth_status FROM animals WHERE id=ANY($1::bigint[])", list(self._gap_watch))}
            registry_engine.resolve_gaps(self, candidates, found, is_active)
        # Pending births that finished since the previous tick.
        if self._pending_ids:
            flipped = [r["id"] for r in await self.pool.fetch(
                "SELECT id FROM animals WHERE id=ANY($1::bigint[]) AND birth_status='born'",
                list(self._pending_ids))]
            registry_engine.resolve_pending(self, candidates, flipped)
        # Deletions are tombstoned under the same world lock as the tick.
        # The tombstone lands only after MinIO cleanup, so also prune ids
        # whose deletion transaction already committed an outbox row: the
        # outbox insert shares the delete transaction (and its world lock),
        # which closes the window where a tick could process a deleted
        # animal. Table presence is cached; disposable schemas may omit it.
        deleted = {int(x) for x in await self.redis.smembers("world:deleted")}
        if getattr(self, "_deletions_table", None) is None:
            self._deletions_table = bool(await self.pool.fetchval(
                "SELECT to_regclass('animal_deletions') IS NOT NULL"))
        if self._deletions_table:
            deleted |= {int(r["animal_id"]) for r in await self.pool.fetch(
                "SELECT animal_id FROM animal_deletions")}
        fresh = registry_engine.filter_candidates(self, candidates, deleted)
        if fresh:
            rows = await self.pool.fetch("""SELECT a.id,a.name,p.rendered_prompt,p.traits_base,p.attrs_base,p.backstory,p.voice
              FROM animals a JOIN personas p ON p.animal_id=a.id WHERE a.id=ANY($1::bigint[])""", fresh)
            joined = {r["id"] for r in rows}
            for row in rows:
                await self.add_agent(dict(row))
            # Born but persona not visible yet: retry on the next tick.
            self._pending_ids.update(c for c in fresh if c not in joined)
            for r in await self.pool.fetch(
                    "SELECT id,name,species,species_label,diet,custom_foods,habitat,nocturnal,created_at,exp FROM animals WHERE id=ANY($1::bigint[])", fresh):
                meta = dict(r)
                self._exp[r["id"]] = int(meta.pop("exp"))
                self._meta[r["id"]] = meta

    async def _prepare_tick(self, ctx: TickContext) -> None:
        await self._ensure_registry()
        await self._refresh_registry()
        snapshot=await self.get_snapshot(); clock=game_time()
        batch = []
        from ..domain import workshop
        raw_resources = await self.redis.get('world:resources')
        resources = workshop.resource_state(json.loads(raw_resources) if raw_resources else [])
        self._workshop_events = []
        self._workshop_snapshot = snapshot
        # Also repair a committed DB write after a failed snapshot publication.
        await self.reconcile_snapshot(snapshot)
        world = await sync_weather(self.pool, self.redis, game_date(clock), self.publish)
        from ..domain.planting import advance_growth
        async with self.pool.acquire() as conn:
            await advance_growth(conn, game_date(clock))
            if await self.redis.get('growth:pruned-day') != clock['day']:
                from app.domain.growth import prune_exp_events
                await prune_exp_events(conn)
                await self.redis.set('growth:pruned-day', clock['day'])
        plans = await self._prepare_cognition(clock)
        animals={aid: dict(meta) for aid, meta in self._meta.items()}
        friend_edges = await self.pool.fetch("SELECT a_id,b_id FROM relationships WHERE affinity>0")
        friends_by_id = {}
        for edge in friend_edges:
            friends_by_id.setdefault(edge['a_id'], set()).add(edge['b_id'])
            friends_by_id.setdefault(edge['b_id'], set()).add(edge['a_id'])
        fed_rows = await self.pool.fetch("""SELECT DISTINCT COALESCE(target_id,actor_id) AS animal_id
            FROM world_events WHERE action IN ('visitor_feed','feed')
            AND ts >= now()-interval '10 minutes'""")
        fed_ids = {row['animal_id'] for row in fed_rows}
        born_ids = set(animals)
        for key in list(snapshot):
            if not str(key).isdigit() or int(key) not in born_ids:
                snapshot.pop(key, None)
        for aid in list(self.agents):
            if aid not in born_ids:
                self.agents.pop(aid, None); self.locks.pop(aid, None)
        directives = await execute_calendar(self, game_date(clock), clock, world, animals, snapshot)
        ctx.snapshot, ctx.clock, ctx.events = kernel_snapshot(snapshot), clock, batch
        ctx.data.update(resources=resources, world=world, plans=plans, animals=animals,
                        friends_by_id=friends_by_id, fed_ids=fed_ids, directives=directives)

    async def _prepare_cognition(self, clock):
        aids = list(self.agents)
        rows = await self.pool.fetch(
            'SELECT animal_id,plan,source,usage FROM daily_plans WHERE plan_date=$1 AND animal_id=ANY($2::bigint[])',
            game_date(clock), aids) if aids else ()
        return {row['animal_id']: row['plan'] for row in rows if self._usable_plan(row)}

    def persona_factory(self, data: dict) -> dict:
        return {key: data[key] for key in PERSONA_FIELDS if key in data}

    def economy(self):
        from .adapters import ZooEconomyAdapter
        return ZooEconomyAdapter(self)

    def needs_decay(self, agent, minutes: int) -> None:
        # Zoo's decay is per decision, not wall-clock proportional.
        own, animal, weather = agent
        state = own.setdefault('state', {})
        previous = own.get('action')
        for key in ('satiety', 'energy', 'vigilance'):
            by_action = NEED_DECAY[key]
            state[key] = clamp(float(state.get(key, NEED_DEFAULTS[key])) -
                               by_action.get(previous, by_action[None]), *NEED_BOUNDS)
        mood = float(state.get('mood', NEED_DEFAULTS['mood']))
        target, recovery, ordinary, snow = NEED_DECAY['mood']
        decay = snow if weather == 'snow' and animal_sector(animal) == 'snow' else ordinary
        state['mood'] = clamp(mood + (recovery if mood < target else -decay if mood > target else 0), *NEED_BOUNDS)

    async def _decide_tick(self, ctx: TickContext) -> None:
        from ..domain import workshop
        snapshot = zoo_snapshot(ctx.snapshot, self._workshop_snapshot)
        clock, batch = ctx.clock, ctx.events
        resources, world, plans, animals, friends_by_id, fed_ids, directives = (
            ctx.data[key] for key in ('resources', 'world', 'plans', 'animals',
                                     'friends_by_id', 'fed_ids', 'directives'))
        for aid in list(self.agents):
            try:
                own=snapshot.get(str(aid)); animal=animals.get(aid)
                if not own or not animal: continue
                if await self.reconcile_habitat(aid, own, animal):
                    own['_migrationTick'] = True
                    continue  # The migration tick preserves exact needs and its rest spawn.
                self.needs_decay((own, animal, world['weather']), 0)
                state = own['state']
                own['weather'] = world['weather']
                if own.get("interaction") and float(own["interaction"].get("until",0)) < datetime.now(timezone.utc).timestamp(): own.pop("interaction",None)
                item = next((p for p in plans.get(aid, []) if p["start"] <= clock["hhmm"] <= p["end"]), {"activity": "walk", "label": "散步"})
                changed_slot = own.get("scheduleKey") != f"{clock['day']}:{item.get('start')}"
                own["scheduleItem"] = item
                own["scheduleKey"] = f"{clock['day']}:{item.get('start')}"
                planned = default_activity(item['activity'], animal, clock['hhmm'], state)
                if world['weather'] == 'rain' and planned in {'scenic','visit','social','sunbathe','friend'}:
                    planned = 'shelter'
                event = directives.get(aid)
                if event:
                    planned = 'social'
                chooser = self.choose_activity
                # The frozen simulator patches the legacy two-argument hook on
                # the instance; normal subclass hooks use the three-argument
                # world-harness contract.
                if getattr(chooser, '__self__', None) is None:
                    activity = chooser(planned, state)
                else:
                    activity = chooser(state, planned, world)
                attending = bool(event and activity == planned)
                if attending:
                    event_goal = event['goals'][0]
                    if own.get('eventGoal') != event_goal: changed_slot = True
                    own['eventGoal'] = event_goal
                else:
                    own.pop('eventGoal', None)
                if own.get('calendarEvent') != (event['id'] if attending else None):
                    changed_slot = True
                own['calendarEvent'] = event['id'] if attending else None
                own['calendarEventType'] = event['eventType'] if attending else None
                # Rain shortens the post-meal outdoor pause, not food gains or cooldown.
                last_meal = float((own.get('completedIntentAt') or {}).get('forage', 0))
                if (world['weather'] == 'rain' and activity == 'forage'
                        and float(state['satiety']) >= RAIN_FORAGE_RULE['satiety_threshold']
                        and RAIN_FORAGE_RULE['cooldown_seconds'] <= time.time() - last_meal < RAIN_FORAGE_RULE['window_seconds']):
                    activity = 'shelter'
                if "tile" not in own: own.update(spawn_state(animal))
                else: migrate_snapshot_state(own, animal)
                if activity == 'forage' and state['satiety'] < RAIN_FORAGE_RULE['satiety_threshold']:
                    if await workshop.consume(self, aid, own, 2):
                        own.update(intent='forage', action='eat', phase='acting', phaseLabel='😋 吃了背包里的食品')
                        workshop.release_reservation(own, aid, resources)
                        if own.get('crafting'):
                            await workshop.tick(self, aid, own, animal, 'forage', clock, resources)
                        else:
                            own.pop('workshopArrival', None)
                        own['forageTarget'] = None
                        own['path'] = []
                        own.setdefault('completedIntentAt', {})['forage'] = time.time()
                        continue
                if await workshop.tick(self, aid, own, animal, activity, clock, resources, observations=batch):
                    own['updated_at'] = datetime.now(timezone.utc).isoformat()
                    from ..domain.schedule_progress import mark_completed
                    if mark_completed(own, clock, plans.get(aid, [])):
                        from ..domain.progression import award
                        await award(self, aid, 'schedule', game_date(clock), own)
                    continue
                state = own['state']  # Production commits replace the copied own/state.
                if activity in {'gather', 'craft'}:
                    activity = 'social'
                was_moving = bool(own.get("path"))
                arrived = self._grid.advance_movement(own)
                prior_intent = own.get("intent")
                if was_moving and arrived and prior_intent in {"visit", "friend", "social", "groom"}:
                    interactions.arrived(batch, aid, own, prior_intent, snapshot)
                needs_route = changed_slot or activity == "friend" or own.get("intent") != activity or (arrived and own.get("phase") != "acting") or (activity == "forage" and not own.get("forageTarget"))
                if needs_route:
                    if activity == "forage": goals,source_id=await self.forage_destination(own,animal); target=None; own["forageTarget"]=source_id
                    elif attending:
                        goals, target = event['goals'], None
                        own['forageTarget'] = None
                    else:
                        destination_context = {'snapshot': snapshot}
                        goals = self.destination((own, aid, animal), activity, destination_context)
                        target = destination_context['target']
                        own['forageTarget'] = None
                    if not attending and activity in {'walk', 'rest', 'social', 'play', 'sunbathe', 'groom'}:
                        from ..domain.visitor_presence import approach_goal
                        nearby = await approach_goal(self.pool, self.redis, aid, animal, own, random)
                        if nearby:
                            goals = nearby
                    route=self._grid.start_path(own,goals,animal)
                    own.update({"intent":activity,"intentLabel":item["label"] if activity == item["activity"] else ACTIVITY_LABELS[activity],"intentIcon":INTENT_ICONS[activity],"targetId":target,"phase":"moving" if route else "acting"})
                    arrived = not route
                    if (arrived and not was_moving and (changed_slot or prior_intent != activity)
                            and activity in {"visit", "friend", "social", "groom"} and own["tile"] in goals):
                        interactions.arrived(batch, aid, own, activity, snapshot)
                if not arrived:
                    own["action"]="move"; own["phase"]="moving"
                    own["phaseLabel"]="🍎 去觅食" if activity=="forage" else "💧 去喝水" if activity=="drink" else ACTIVITY_LABELS[activity]
                else:
                    own["action"]="sleep" if activity=="sleep" else ("eat" if activity=="forage" else "rest"); own["phase"]="acting"
                    own["phaseLabel"]="🍎 吃饭中" if activity=="forage" else "💧 喝水中" if activity=="drink" else "💤 休息中" if activity in {"rest","sleep"} else ACTIVITY_LABELS[activity]
                    last=own.get("completedIntentAt") or {}; now_ts=datetime.now(timezone.utc).timestamp()
                    if now_ts-float(last.get(activity,0))>=ACTIVITY_NUMBERS["completion_cooldown"]: await self.complete_activity((aid, own, animal), activity, batch); last[activity]=now_ts; own["completedIntentAt"]=last
                contexts = {'any', world['weather']}
                if aid in fed_ids:
                    contexts.add('fed')
                if any(str(fid) in snapshot and math.dist(
                        own.get('pos', own['tile']),
                        snapshot[str(fid)].get('pos', snapshot[str(fid)].get('tile', [0, 0]))) <= 3
                       for fid in friends_by_id.get(aid, ())):
                    contexts.add('friend')
                if clock['hhmm'] < '06:00' or clock['hhmm'] >= '18:00':
                    contexts.add('night'); contexts.discard('sunny')
                if any(math.dist(own.get('pos', own['tile']), t) <= 3 for t in tiles_of_address(f'{animal_sector(animal)}:drink')):
                    contexts.add('water')
                if attending:
                    own.pop('signatureAction', None)
                    own.update(intentLabel=event['label'], phaseLabel=event['label'], actionAnim=event['animation'])
                    if event['eventType'] == 'morning_chorus':
                        from ..domain.species_behavior import eligible_actions
                        song = next((a for a in eligible_actions(animal, contexts, {}) if a.animation == 'note'), None)
                        if song:
                            own.update(signatureAction=song.id, phaseLabel=song.label, actionAnim='note')
                else:
                    await signature_tick(self.pool, aid, animal, own, contexts, clock['day'])
                from ..domain.progression import award
                from ..domain.schedule_progress import mark_completed
                if own.get('signatureAction'):
                    await award(self, aid, 'signature', game_date(clock), own)
                if attending and own.get('phase') == 'acting' and own.get('growthEvent') != event['id']:
                    await award(self, aid, 'event', game_date(clock), own)
                    own['growthEvent'] = event['id']
                if mark_completed(own, clock, plans.get(aid, [])):
                    await award(self, aid, 'schedule', game_date(clock), own)
                own.setdefault("forageTarget",None); own["updated_at"]=datetime.now(timezone.utc).isoformat()
            except Exception:
                print(f"world tick animal {aid} failed:", flush=True)
                traceback.print_exc()
        ctx.snapshot = kernel_snapshot(snapshot)

    def _settlement_adapter(self):
        return Settlement(
            snapshot=lambda ctx: zoo_snapshot(ctx.snapshot, self._workshop_snapshot),
            social=self._settle_social,
            finalize_snapshot=self._remove_migration_markers,
            resources=self._save_resources,
            immediate_events=lambda: self._workshop_events,
            publish_event=self.publish,
            checkpoint=self.snapshot_daily,
            publish_rows=self._publish_observation_rows,
            persist_rows=self._persist_observation_rows,
            after=self._schedule_director,
            retention=interactions.RETENTION,
        )

    async def _settle_social(self, ctx: TickContext, snapshot: dict):
        await self.process_encounters(snapshot, ctx.events)
        return await npc.patrol(self, ctx.clock, snapshot, ctx.data['animals'])

    @staticmethod
    def _remove_migration_markers(snapshot):
        for own in snapshot.values():
            own.pop('_migrationTick', None)

    async def _save_resources(self, ctx: TickContext):
        await self.redis.set('world:resources', json.dumps(ctx.data['resources']))

    async def _publish_observation_rows(self, rows):
        await interactions.publish_rows(self.redis, rows)

    async def _persist_observation_rows(self, clock, batch):
        return await interactions.persist(self.pool, clock, batch, details=True)

    def _schedule_director(self):
        # Director I/O is budgeted and deliberately outside the snapshot lock.
        # A job claim makes retries restart-safe; it never blocks animal ticks.
        try:
            if os.getenv('ZOO_SIMULATION') != '1':
                from ..domain.npc.director import run_jobs
                asyncio.create_task(run_jobs(self))
        except Exception:
            traceback.print_exc()

    async def snapshot_daily(self, snapshot: dict[str, Any]):
        keys = [int(k) for k in snapshot if str(k).isdigit()]
        if not keys: return
        async with self.pool.acquire() as conn:
            by_id = {r["animal_id"]: r for r in await conn.fetch(
                "SELECT animal_id,traits_now,attrs_now FROM personas WHERE animal_id=ANY($1::bigint[])", keys)}
            ids, states, traits, attrs = [], [], [], []
            for key in keys:
                p = by_id.get(key)
                if p:
                    ids.append(key)
                    states.append(snapshot[str(key)].get("state", {}))
                    traits.append(dict(p["traits_now"]))
                    attrs.append(dict(p["attrs_now"]))
            if ids:
                await conn.execute("""INSERT INTO attr_snapshots(animal_id,snapshot_date,state,traits_now,attrs_now)
                  SELECT animal_id,(now() AT TIME ZONE 'Asia/Shanghai')::date,state,traits_now,attrs_now
                  FROM unnest($1::bigint[],$2::jsonb[],$3::jsonb[],$4::jsonb[]) WITH ORDINALITY AS u(animal_id,state,traits_now,attrs_now,ord)
                  ORDER BY ord
                  ON CONFLICT(animal_id,snapshot_date) DO UPDATE SET state=EXCLUDED.state,traits_now=EXCLUDED.traits_now,attrs_now=EXCLUDED.attrs_now""",
                  ids, states, traits, attrs)

    async def loop(self):
        while not self.stop.is_set():
            try:
                await self.ensure_daily_plans()
                await self.tick()
            except asyncio.CancelledError: raise
            except Exception:
                print("world tick failed:", flush=True)
                traceback.print_exc()
            try: await asyncio.wait_for(self.stop.wait(),self.interval)
            except asyncio.TimeoutError: pass
