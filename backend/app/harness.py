import asyncio
import json
import math
import os
import random
import traceback
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from agentscope.agent import Agent
from agentscope.credential import OpenAICredential
from agentscope.formatter import OpenAIMultiAgentFormatter
from agentscope.model import OpenAIChatModel
from agentscope.state import AgentState

from .core import clamp, llm_json, render_prompt, state_default
from .legacy import DIETS, DIET_FOODS, FOOD_LABEL, SOURCE_MAP, _ensure_and_refresh_sources
from .world import (HABITAT_SECTOR, advance_movement, animal_sector, find_path,
                    interact_tiles, migrate_snapshot_state, random_tile_in_arena,
                    spawn_state, start_path, tiles_of_address, world_map)

SHANGHAI = ZoneInfo("Asia/Shanghai")
ACTIVITY_LABELS = {"forage": "觅食", "drink": "饮水", "walk": "散步", "social": "社交", "rest": "休息", "sleep": "睡觉"}
INTENT_ICONS = {"forage": "🍎", "drink": "💧", "walk": "🐾", "social": "👋", "rest": "💤", "sleep": "💤", "play": "❤️", "yield": "↩️", "confront": "💢"}
SCENIC_VISIT_ARENAS = [
    key for key in world_map()["addressTiles"]
    if key.rsplit(":", 1)[-1] in {"social", "activity"}
    and key.split(":", 1)[0] not in HABITAT_SECTOR.values()
]


def local_now() -> datetime:
    return datetime.now(SHANGHAI)


def fallback_plan(traits: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    traits = traits or {}
    social = float(traits.get("sociability", 5) or 5)
    playful = float(traits.get("playfulness", 5) or 5)
    afternoon = "social" if social >= 5 else ("walk" if playful >= 4 else "rest")
    return [
        {"start": "00:00", "end": "05:59", "activity": "sleep", "label": "睡觉"},
        {"start": "06:00", "end": "07:29", "activity": "drink", "label": "晨起饮水"},
        {"start": "07:30", "end": "10:29", "activity": "forage", "label": "觅食"},
        {"start": "10:30", "end": "12:29", "activity": "walk", "label": "散步"},
        {"start": "12:30", "end": "14:29", "activity": "rest", "label": "午休"},
        {"start": "14:30", "end": "17:29", "activity": afternoon, "label": ACTIVITY_LABELS[afternoon]},
        {"start": "17:30", "end": "19:29", "activity": "forage", "label": "傍晚觅食"},
        {"start": "19:30", "end": "21:29", "activity": "social", "label": "晚间社交"},
        {"start": "21:30", "end": "23:59", "activity": "sleep", "label": "睡觉"},
    ]


class AnimalHarness:
    def __init__(self, pool, redis):
        self.pool, self.redis = pool, redis
        self.agents: dict[int, Agent] = {}
        self.locks: dict[int, asyncio.Lock] = {}
        self.stop = asyncio.Event()
        credential = OpenAICredential(api_key=os.environ["LLM_API_KEY"], base_url=os.environ["LLM_BASE_URL"])
        self.model = OpenAIChatModel(credential=credential, model=os.environ.get("LLM_CHAT_MODEL") or os.environ["LLM_MODEL"], stream=False, formatter=OpenAIMultiAgentFormatter(), client_kwargs={"timeout": 90})
        self.interval = max(10.0, float(os.getenv("WORLD_DECISION_MINUTES", "3")) * 60)

    async def restore(self):
        rows = await self.pool.fetch("""SELECT a.id,a.name,a.habitat,p.traits_base,p.attrs_base,p.traits_now,p.attrs_now,p.backstory,p.voice,p.rendered_prompt,s.state
          FROM animals a JOIN personas p ON p.animal_id=a.id LEFT JOIN agent_states s ON s.animal_id=a.id""")
        snapshot = await self.get_snapshot()
        for row in rows:
            await self.add_agent(dict(row))
            key = str(row["id"])
            if key not in snapshot:
                snapshot[key] = state_default(row["habitat"])
            own = snapshot[key]
            own["habitat"] = row["habitat"]
            animal = {"habitat": row["habitat"]}
            if "tile" not in own:
                own.update(spawn_state(animal))
            else:
                migrate_snapshot_state(own, animal)
            advance_movement(own)
        await self.save_snapshot(snapshot)
        await self.run_daily_cognition()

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

    async def get_snapshot(self) -> dict[str, Any]:
        raw = await self.redis.get("world:snapshot")
        if not raw: return {}
        try: return json.loads(raw)
        except (ValueError, TypeError): return {}

    async def save_snapshot(self, snapshot: dict[str, Any]):
        # Atomic with lifecycle tombstones: an in-flight tick cannot resurrect
        # a deleted animal by saving an older copy of the snapshot.
        await self.redis.eval("""
          local snap = cjson.decode(ARGV[1])
          for _, aid in ipairs(redis.call('SMEMBERS', 'world:deleted')) do
            snap[aid] = nil
          end
          redis.call('SET', 'world:snapshot', cjson.encode(snap))
          return 1
        """, 0, json.dumps(snapshot, ensure_ascii=False))

    async def publish(self, event: dict[str, Any]):
        await self.redis.publish("world:events", json.dumps(event, ensure_ascii=False, default=str))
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
        return event

    async def remember_event(self, event: dict[str, Any]):
        action = str(event.get("action") or "")
        actor, target = event.get("actor_id"), event.get("target_id")
        participants = [int(x) for x in {actor, target} if x is not None]
        if action == "animal_born": participants = [r["id"] for r in await self.pool.fetch("SELECT id FROM animals WHERE birth_status='born'")]
        if not participants: return
        names = {r["id"]: r["name"] for r in await self.pool.fetch("SELECT id,name FROM animals WHERE id=ANY($1::bigint[])", participants)}
        delta = event.get("delta") or {}
        visitor = str(delta.get("nickname") or "游客")
        food = str(delta.get("foodLabel") or delta.get("foodId") or "食物")
        if action in {"visitor_feed", "feed"}: text, importance = f"被{visitor}喂了{food}", 7
        elif action in {"visitor_pet", "pet", "visitor_soothe"}: text, importance = f"被{visitor}温柔地抚摸了", 6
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
            await self.pool.execute("""INSERT INTO animal_memories(animal_id,event_id,happened_at,importance,content,metadata)
              VALUES($1,$2,COALESCE($3::timestamptz,now()),$4,$5,$6::jsonb) ON CONFLICT(animal_id,event_id) DO NOTHING""",
              aid, event["id"], datetime.fromisoformat(event["ts"]) if isinstance(event.get("ts"), str) else event.get("ts"), importance, personal, {"action": action, "otherId": other})
            if importance >= 5:
                # A significant memory can arrive after the daily fallback reflection. Replace
                # that stale fallback deterministically, without spending another LLM call.
                await self.pool.execute("""UPDATE animal_reflections SET
                  thought=$3, source='rules'
                  WHERE animal_id=$1 AND reflection_date=$2
                    AND (thought LIKE '%没有留下可供反思的新记忆%'
                      OR thought='今天很平静，想按自己的节奏探索园子。')""",
                  aid, local_now().date(), f"最近{personal}，心里还留着一点感觉。")

    async def generate_plan(self, aid: int, force: bool = False) -> dict[str, Any]:
        today = local_now().date()
        if not force:
            existing = await self.pool.fetchrow("SELECT plan,source FROM daily_plans WHERE animal_id=$1 AND plan_date=$2", aid, today)
            if existing: return {"plan": existing["plan"], "source": existing["source"]}
        row = await self.pool.fetchrow("""SELECT a.name,a.species_label,a.habitat,p.traits_now,p.attrs_now,p.backstory,
          COALESCE((SELECT jsonb_agg(x) FROM (SELECT content,importance,happened_at FROM animal_memories WHERE animal_id=a.id ORDER BY happened_at DESC LIMIT 6) x),'[]') memories
          FROM animals a JOIN personas p ON p.animal_id=a.id WHERE a.id=$1""", aid)
        if not row: return {"plan": [], "source": "rules"}
        plan, source, usage = fallback_plan(dict(row["traits_now"])), "rules", {}
        prompt = "为动物生成今天作息。结合性格、属性、栖息地和最近记忆。覆盖00:00-23:59，只用forage/drink/walk/social/rest/sleep。严格返回JSON：{plan:[{start:'HH:MM',end:'HH:MM',activity:'...',label:'简短中文'}]}，6到10段。"
        try:
            result, usage = await llm_json([{"role":"system","content":prompt},{"role":"user","content":json.dumps(dict(row),ensure_ascii=False,default=str)}], model_env="LLM_CHAT_MODEL")
            candidate = result.get("plan")
            if isinstance(candidate, list) and 6 <= len(candidate) <= 10 and all(x.get("activity") in ACTIVITY_LABELS for x in candidate):
                plan, source = candidate, "llm"
        except Exception: pass
        await self.pool.execute("""INSERT INTO daily_plans(animal_id,plan_date,plan,source,usage) VALUES($1,$2,$3::jsonb,$4,$5::jsonb)
          ON CONFLICT(animal_id,plan_date) DO UPDATE SET plan=EXCLUDED.plan,source=EXCLUDED.source,usage=EXCLUDED.usage,updated_at=now()""", aid, today, plan, source, usage)
        return {"plan": plan, "source": source}

    async def ensure_daily_plans(self):
        ids = await self.pool.fetch("SELECT id FROM animals WHERE birth_status='born' ORDER BY id")
        for row in ids:
            await self.generate_plan(row["id"])

    async def run_daily_cognition(self):
        await self.ensure_daily_plans()
        ids = await self.pool.fetch("SELECT id FROM animals WHERE birth_status='born' ORDER BY id")
        for row in ids:
            await self.reflect(row["id"])

    async def reflect(self, aid: int, force: bool = False) -> dict[str, Any]:
        today = local_now().date()
        if not force:
            old = await self.pool.fetchrow("SELECT * FROM animal_reflections WHERE animal_id=$1 AND reflection_date=$2", aid, today)
            if old:
                fallback = "没有留下可供反思的新记忆" in old["thought"] or old["thought"] == "今天很平静，想按自己的节奏探索园子。"
                if fallback:
                    memory = await self.pool.fetchrow("SELECT content FROM animal_memories WHERE animal_id=$1 AND importance>=5 ORDER BY happened_at DESC LIMIT 1", aid)
                    if memory:
                        thought = f"最近{memory['content']}，心里还留着一点感觉。"
                        await self.pool.execute("UPDATE animal_reflections SET thought=$3 WHERE animal_id=$1 AND reflection_date=$2", aid, today, thought)
                        return {**dict(old), "thought": thought}
                return dict(old)
        animal = await self.pool.fetchrow("SELECT a.name,p.traits_now,p.backstory FROM animals a JOIN personas p ON p.animal_id=a.id WHERE a.id=$1", aid)
        memories = await self.pool.fetch("SELECT content,importance,metadata,happened_at FROM animal_memories WHERE animal_id=$1 AND happened_at>=now()-interval '24 hours' ORDER BY happened_at DESC LIMIT 20", aid)
        rels = await self.pool.fetch("""SELECT r.*,a.name other_name,a.id other_id FROM relationships r JOIN animals a ON a.id=CASE WHEN r.a_id=$1 THEN r.b_id ELSE r.a_id END WHERE r.a_id=$1 OR r.b_id=$1 ORDER BY r.last_interaction_at DESC NULLS LAST LIMIT 6""", aid)
        thought, target_id, impression, affinity_delta, mood_delta, source, usage = "今天很平静，想按自己的节奏探索园子。", None, "", 0.0, 0.0, "rules", {}
        if memories:
            thought = f"最近{memories[0]['content']}，心里还留着一点感觉。"
        prompt = "根据动物近24小时记忆做一次反思。返回JSON：thought(1-2句最近心情/想法), target_id(印象变化对象id或null), impression(一句印象或空), affinity_delta(-0.03到0.03), mood_delta(-2到2)。不要编造记忆。"
        try:
            payload = {"animal": dict(animal) if animal else {}, "memories": [dict(x) for x in memories], "relationships": [dict(x) for x in rels]}
            result, usage = await llm_json([{"role":"system","content":prompt},{"role":"user","content":json.dumps(payload,ensure_ascii=False,default=str)}], model_env="LLM_CHAT_MODEL")
            thought = str(result.get("thought") or thought)[:300]
            valid_targets = {r["other_id"] for r in rels}; candidate = result.get("target_id")
            target_id = int(candidate) if candidate and int(candidate) in valid_targets else None
            impression = str(result.get("impression") or "")[:300]
            affinity_delta = clamp(float(result.get("affinity_delta", 0)), -.03, .03) if target_id else 0
            mood_delta = clamp(float(result.get("mood_delta", 0)), -2, 2)
            source = "llm"
        except Exception: pass
        await self.pool.execute("""INSERT INTO animal_reflections(animal_id,reflection_date,thought,target_id,impression,affinity_delta,mood_delta,source,usage)
          VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9::jsonb) ON CONFLICT(animal_id,reflection_date) DO NOTHING""", aid,today,thought,target_id,impression,affinity_delta,mood_delta,source,usage)
        snapshot = await self.get_snapshot()
        if str(aid) in snapshot:
            state = snapshot[str(aid)].setdefault("state", {}); state["mood"] = clamp(float(state.get("mood",70))+mood_delta,0,100)
            await self.save_snapshot(snapshot)
        if target_id:
            a,b=sorted((aid,target_id))
            await self.pool.execute("UPDATE relationships SET affinity=LEAST(1,GREATEST(-1,affinity+$3)),summary=CASE WHEN $4='' THEN summary ELSE $4 END WHERE a_id=$1 AND b_id=$2",a,b,affinity_delta,impression)
        return {"thought":thought,"source":source}

    def current_activity(self, plan: list[dict[str, Any]]) -> str:
        hm = local_now().strftime("%H:%M")
        for item in plan:
            if str(item.get("start","00:00")) <= hm <= str(item.get("end","23:59")):
                return str(item.get("activity","walk"))
        return "walk"

    @staticmethod
    def choose_activity(planned: str, state: dict[str, Any]) -> str:
        if planned == "sleep" and float(state["satiety"]) >= 15:
            return "sleep"
        if float(state["satiety"]) < 35:
            return "forage"
        if float(state["energy"]) < 25:
            return "rest"
        if float(state["mood"]) < 35:
            return "drink"
        return planned

    def destination_tiles(self, activity: str, own: dict[str, Any], snapshot: dict[str, Any], aid: int, animal: dict[str, Any]) -> tuple[list[list[int]], int|None]:
        sector = animal_sector({**animal, "habitat": own.get("habitat", "林地")}) or "forest"
        target_id = None
        if activity == "drink":
            goals = tiles_of_address(f"{sector}:drink")
            if not goals:
                drinks = [tiles for key, tiles in world_map()["addressTiles"].items() if key.endswith(":drink") and tiles]
                pos = own.get("pos", own.get("tile", [0, 0]))
                goals = min(drinks, key=lambda tiles: min(math.dist(pos, tile) for tile in tiles), default=[])
        elif activity in {"rest", "sleep"}: goals = tiles_of_address(f"{sector}:rest")
        elif activity == "social":
            peers = [(int(k),v) for k,v in snapshot.items() if int(k) != aid]
            if peers:
                pos = own.get("pos", own.get("tile", [0,0]))
                target_id,target = min(peers, key=lambda kv: math.dist(pos, kv[1].get("pos", kv[1].get("tile", [0,0]))))
                goals = [target.get("tile", [0,0])]
            else: goals = tiles_of_address(f"{sector}:activity")
        else:
            roll = random.random()
            if roll < .60:
                address = f"{sector}:activity"
            elif roll < .85:
                visit = random.choice([s for s in HABITAT_SECTOR.values() if s != sector])
                address = f"{visit}:activity"
            else:
                address = random.choice(SCENIC_VISIT_ARENAS) if SCENIC_VISIT_ARENAS else f"{sector}:activity"
            goals = tiles_of_address(address)
        return goals, target_id

    async def forage_destination(self, own: dict[str, Any], animal: dict[str, Any]) -> tuple[list[list[int]], str]:
        sector = animal_sector({**animal, "habitat": own.get("habitat", "林地")}) or "forest"
        candidates = [(sid, obj) for sid, obj in world_map()["objects"].items()
                      if obj.get("sourceId") and (tiles_of_address(f"{sector}:forage:{obj['type']}") or
                      any(world_map()["layers"]["sector"][t[1]][t[0]] == sector for t in obj["tiles"]))]
        async with self.pool.acquire() as conn, conn.transaction():
            await _ensure_and_refresh_sources(conn)
            stocks = {r["id"]: int(r["stock"]) for r in await conn.fetch("SELECT id,stock FROM sources")}
        custom_foods = animal.get("custom_foods") or []
        mains = list(custom_foods) if custom_foods else (DIET_FOODS.get(animal.get("diet"), []) if animal.get("species") == "custom" else DIETS.get(animal.get("species"), []))
        preferred = [item for item in candidates if stocks.get(item[0],0) >= 1 and SOURCE_MAP.get(item[0],{}).get("food") in mains]
        available = [item for item in candidates if stocks.get(item[0],0) >= 1]
        source_id, _obj = random.choice(preferred or available or candidates)
        return interact_tiles(source_id), source_id

    async def complete_activity(self, aid: int, own: dict[str, Any], activity: str, animal: dict[str, Any]):
        state=own.setdefault("state",{}); event_action=activity; delta: dict[str, Any] = {"source":"autonomous"}
        if activity=="forage":
            source_id = own.get("forageTarget"); source = SOURCE_MAP.get(source_id or ""); ate = False
            if source:
                async with self.pool.acquire() as conn, conn.transaction():
                    await _ensure_and_refresh_sources(conn)
                    row = await conn.fetchrow("SELECT stock FROM sources WHERE id=$1 FOR UPDATE", source_id)
                    if row and row["stock"] >= 1:
                        await conn.execute("UPDATE sources SET stock=stock-1,updated_at=$2 WHERE id=$1", source_id, int(datetime.now(timezone.utc).timestamp()*1000)); ate=True
            before=float(state.get("satiety",75)); food = source["food"] if source else ""
            custom_foods=animal.get("custom_foods") or []; mains=list(custom_foods) if custom_foods else (DIET_FOODS.get(animal.get("diet"),[]) if animal.get("species")=="custom" else DIETS.get(animal.get("species"),[]))
            gain=20 if ate and food in mains else 12 if ate else 5; state["satiety"]=clamp(before+gain,0,100); event_action="self_forage"
            source_label = source["label"] if source else "采集点"; food_label=FOOD_LABEL.get(food,"食物")
            memory = f"在{source_label}吃到了{food_label}，肚子舒服多了" if ate else f"去了{source_label}，但没找到什么吃的"
            delta.update({"sourceId":source_id,"food":food,"foodLabel":food_label,"satietyBefore":before,"satietyAfter":state["satiety"],"found":ate,"memoryText":memory})
            own["phaseLabel"]="😋 吃饱了" if ate else "🍂 没找到吃的"
        elif activity=="drink":
            state["mood"]=clamp(float(state.get("mood",70))+6,0,100); own["phaseLabel"]="💧 喝过水了"
        elif activity in {"rest","sleep"}:
            state["energy"]=clamp(float(state.get("energy",80))+(8 if activity=="rest" else 14),0,100); own["phaseLabel"]="💤 休息中"
        else: return
        delta["state"] = state
        await self.write_event(aid,event_action,delta=delta)

    async def advance_paths(self):
        """Advance active routes and settle arrivals without making new decisions."""
        lock = self.redis.lock("lock:world:snapshot", timeout=30, blocking_timeout=20)
        async with lock:
            snapshot = await self.get_snapshot()
            moving_ids = [int(key) for key, own in snapshot.items()
                          if str(key).isdigit() and own.get("path")]
            if not moving_ids:
                return 0
            animals = {row["id"]: dict(row) for row in await self.pool.fetch(
                "SELECT id,species,diet,custom_foods,habitat FROM animals WHERE id=ANY($1::bigint[]) AND birth_status='born'",
                moving_ids,
            )}
            settled = 0
            for aid in moving_ids:
                own, animal = snapshot.get(str(aid)), animals.get(aid)
                if not own or not animal or not advance_movement(own):
                    continue
                activity = str(own.get("intent") or "")
                own["phase"] = "acting"
                own["action"] = "sleep" if activity == "sleep" else ("eat" if activity == "forage" else "rest")
                own["phaseLabel"] = ("🍎 吃饭中" if activity == "forage" else "💧 喝水中" if activity == "drink"
                                     else "💤 休息中" if activity in {"rest", "sleep"} else ACTIVITY_LABELS.get(activity, activity))
                if activity in {"forage", "drink", "rest", "sleep"}:
                    await self.complete_activity(aid, own, activity, animal)
                    last = own.get("completedIntentAt") or {}
                    last[activity] = datetime.now(timezone.utc).timestamp()
                    own["completedIntentAt"] = last
                    settled += 1
                own["updated_at"] = datetime.now(timezone.utc).isoformat()
            await self.save_snapshot(snapshot)
            return settled

    async def process_encounters(self, snapshot: dict[str, Any]):
        ids=sorted(int(k) for k in snapshot)
        for i,aid in enumerate(ids):
            for bid in ids[i+1:]:
                wa,wb=snapshot[str(aid)],snapshot[str(bid)]
                pa, pb = wa.get("pos", wa.get("tile", [0,0])), wb.get("pos", wb.get("tile", [0,0]))
                if math.dist(pa, pb) > 2.5: continue
                a,b=sorted((aid,bid)); rel=await self.pool.fetchrow("SELECT * FROM relationships WHERE a_id=$1 AND b_id=$2 AND (last_interaction_at IS NULL OR last_interaction_at<now()-interval '10 minutes')",a,b)
                if not rel: continue
                kind=str(rel["kind"]); affinity=float(rel["affinity"]); trust=float(rel["trust"])
                if kind in {"亲近","玩伴"} or affinity>.25: interaction,icon,da,dt="encounter_play","❤️",.02,.015
                elif kind=="敬畏": interaction,icon,da,dt="encounter_yield","↩️",.005,.005
                elif kind in {"较劲","捕食本能"} or affinity<-.2: interaction,icon,da,dt="encounter_confront","💢",-.015,-.01
                else: continue
                for world in (wa,wb): world["interaction"]={"type":interaction,"icon":icon,"until":(datetime.now(timezone.utc).timestamp()+12)}; world["intentIcon"]=icon
                if interaction=="encounter_yield":
                    # Movement remains path-authoritative; the next decision chooses a safe tile.
                    wa["intent"] = "walk"; wa["path"] = []
                updated=await self.pool.fetchrow("UPDATE relationships SET affinity=LEAST(1,GREATEST(-1,affinity+$3)),trust=LEAST(1,GREATEST(0,trust+$4)),last_interaction_at=now() WHERE a_id=$1 AND b_id=$2 RETURNING affinity,trust",a,b,da,dt)
                await self.write_event(aid,interaction,bid,delta={"relationship":{"affinity":da,"trust":dt,"after":{"affinity":updated["affinity"],"trust":updated["trust"]}}})

    async def tick(self):
        lock = self.redis.lock("lock:world:snapshot", timeout=max(20, self.interval * 2), blocking_timeout=20)
        async with lock:
            await self._tick_locked()

    async def _tick_locked(self):
        missing = await self.pool.fetch("""SELECT a.id,a.name,p.rendered_prompt,p.traits_base,p.attrs_base,p.backstory,p.voice
          FROM animals a JOIN personas p ON p.animal_id=a.id WHERE a.birth_status='born' AND NOT (a.id=ANY($1::bigint[]))""", list(self.agents) or [0])
        for row in missing: await self.add_agent(dict(row))
        snapshot=await self.get_snapshot(); today=local_now().date()
        plans={r["animal_id"]:r["plan"] for r in await self.pool.fetch("SELECT animal_id,plan FROM daily_plans WHERE plan_date=$1",today)}
        animals={r["id"]:dict(r) for r in await self.pool.fetch("SELECT id,species,diet,custom_foods,habitat FROM animals WHERE birth_status='born'")}
        born_ids = set(animals)
        for key in list(snapshot):
            if not str(key).isdigit() or int(key) not in born_ids:
                snapshot.pop(key, None)
        for aid in list(self.agents):
            if aid not in born_ids:
                self.agents.pop(aid, None); self.locks.pop(aid, None)
        for aid in list(self.agents):
            try:
                own=snapshot.get(str(aid)); animal=animals.get(aid)
                if not own or not animal: continue
                state=own.setdefault("state",{}); previous_action=own.get("action")
                state["satiety"]=clamp(float(state.get("satiety",75))-(.4 if previous_action=="sleep" else 1.6 if previous_action=="move" else 1.2),0,100)
                state["energy"]=clamp(float(state.get("energy",80))-(1.2 if previous_action=="move" else .8),0,100); state["vigilance"]=clamp(float(state.get("vigilance",20))-.3,0,100)
                mood=float(state.get("mood",70)); state["mood"]=clamp(mood+(.5 if mood<60 else -.5 if mood>60 else 0),0,100)
                if own.get("interaction") and float(own["interaction"].get("until",0)) < datetime.now(timezone.utc).timestamp(): own.pop("interaction",None)
                planned=self.current_activity(plans.get(aid) or fallback_plan())
                if planned=="sleep" and state["satiety"]>=15: activity="sleep"
                elif state["satiety"]<35: activity="forage"
                elif state["energy"]<25: activity="rest"
                elif state["mood"]<35: activity="drink"
                else: activity=planned
                if "tile" not in own: own.update(spawn_state(animal))
                else: migrate_snapshot_state(own, animal)
                arrived = advance_movement(own)
                needs_route = own.get("intent") != activity or (arrived and own.get("phase") != "acting") or (activity == "forage" and not own.get("forageTarget"))
                if needs_route:
                    if activity == "forage": goals,source_id=await self.forage_destination(own,animal); target=None; own["forageTarget"]=source_id
                    else: goals,target=self.destination_tiles(activity,own,snapshot,aid,animal); own["forageTarget"]=None
                    route=start_path(own,goals,animal)
                    own.update({"intent":activity,"intentLabel":ACTIVITY_LABELS[activity],"intentIcon":INTENT_ICONS[activity],"targetId":target,"phase":"moving" if route else "acting"})
                    arrived = not route
                if not arrived:
                    own["action"]="move"; own["phase"]="moving"
                    own["phaseLabel"]="🍎 去觅食" if activity=="forage" else "💧 去喝水" if activity=="drink" else ACTIVITY_LABELS[activity]
                else:
                    own["action"]="sleep" if activity=="sleep" else ("eat" if activity=="forage" else "rest"); own["phase"]="acting"
                    own["phaseLabel"]="🍎 吃饭中" if activity=="forage" else "💧 喝水中" if activity=="drink" else "💤 休息中" if activity in {"rest","sleep"} else ACTIVITY_LABELS[activity]
                    last=own.get("completedIntentAt") or {}; now_ts=datetime.now(timezone.utc).timestamp()
                    if now_ts-float(last.get(activity,0))>=600: await self.complete_activity(aid,own,activity,animal); last[activity]=now_ts; own["completedIntentAt"]=last
                own.setdefault("forageTarget",None); own["updated_at"]=datetime.now(timezone.utc).isoformat()
            except Exception:
                print(f"world tick animal {aid} failed:", flush=True)
                traceback.print_exc()
        await self.process_encounters(snapshot); await self.save_snapshot(snapshot); await self.snapshot_daily(snapshot)

    async def snapshot_daily(self, snapshot: dict[str, Any]):
        async with self.pool.acquire() as conn:
            for key, world in snapshot.items():
                p=await conn.fetchrow("SELECT traits_now,attrs_now FROM personas WHERE animal_id=$1",int(key))
                if p: await conn.execute("""INSERT INTO attr_snapshots(animal_id,snapshot_date,state,traits_now,attrs_now) VALUES($1,(now() AT TIME ZONE 'Asia/Shanghai')::date,$2::jsonb,$3::jsonb,$4::jsonb)
                  ON CONFLICT(animal_id,snapshot_date) DO UPDATE SET state=EXCLUDED.state,traits_now=EXCLUDED.traits_now,attrs_now=EXCLUDED.attrs_now""",int(key),world.get("state",{}),dict(p["traits_now"]),dict(p["attrs_now"]))

    async def loop(self):
        while not self.stop.is_set():
            try: await self.tick()
            except asyncio.CancelledError: raise
            except Exception:
                print("world tick failed:", flush=True)
                traceback.print_exc()
            try: await asyncio.wait_for(self.stop.wait(),self.interval)
            except asyncio.TimeoutError: pass
