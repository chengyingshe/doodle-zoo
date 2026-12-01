import asyncio
import json
import os
import random
from datetime import date, datetime, timezone
from typing import Any

from agentscope.agent import Agent
from agentscope.credential import OpenAICredential
from agentscope.formatter import OpenAIMultiAgentFormatter
from agentscope.message import Msg, TextBlock
from agentscope.model import OpenAIChatModel
from agentscope.state import AgentState
from pydantic import BaseModel, Field

from .core import PAIR_RULES, clamp, render_prompt, state_default


class Action(BaseModel):
    action: str = Field(pattern="^(move|play|sleep|interact|rest)$")
    target_id: int | None = None
    speech: str = ""


class AnimalHarness:
    def __init__(self, pool, redis):
        self.pool, self.redis = pool, redis
        self.agents: dict[int, Agent] = {}
        self.locks: dict[int, asyncio.Lock] = {}
        self.stop = asyncio.Event()
        credential = OpenAICredential(api_key=os.environ["LLM_API_KEY"], base_url=os.environ["LLM_BASE_URL"])
        self.model = OpenAIChatModel(credential=credential, model=os.environ.get("LLM_CHAT_MODEL") or os.environ["LLM_MODEL"], stream=False, formatter=OpenAIMultiAgentFormatter(), client_kwargs={"timeout": 90})
        self.interval = max(10.0, float(os.getenv("WORLD_DECISION_MINUTES", "3")) * 60)
        self.budget = int(os.getenv("WORLD_DAILY_TOKEN_BUDGET", "0") or 0)
        self.usage = {"date": date.today().isoformat(), "calls": 0, "input_tokens": 0, "output_tokens": 0}

    async def restore(self):
        rows = await self.pool.fetch("""SELECT a.id,a.name,a.habitat,p.traits_base,p.attrs_base,p.traits_now,p.attrs_now,p.backstory,p.voice,p.rendered_prompt,s.state
          FROM animals a JOIN personas p ON p.animal_id=a.id LEFT JOIN agent_states s ON s.animal_id=a.id""")
        snapshot = await self.get_snapshot()
        for row in rows:
            await self.add_agent(dict(row))
            snapshot.setdefault(str(row["id"]), state_default(row["habitat"]))
        await self.save_snapshot(snapshot)

    async def add_agent(self, data: dict[str, Any]):
        aid = int(data.get("animal_id") or data["id"])
        state = None
        raw_state = data.get("state")
        if raw_state:
            try: state = AgentState.model_validate(dict(raw_state))
            except Exception: state = None
        persona = data
        prompt = data.get("rendered_prompt") or render_prompt(data.get("name", f"动物{aid}"), persona)
        self.agents[aid] = Agent(name=data.get("name", f"动物{aid}"), system_prompt=prompt, model=self.model, state=state)
        self.locks.setdefault(aid, asyncio.Lock())

    async def get_snapshot(self) -> dict[str, Any]:
        raw = await self.redis.get("world:snapshot")
        if not raw: return {}
        try: return json.loads(raw)
        except (ValueError, TypeError): return {}

    async def save_snapshot(self, snapshot: dict[str, Any]):
        await self.redis.set("world:snapshot", json.dumps(snapshot, ensure_ascii=False))

    async def publish(self, event: dict[str, Any]):
        await self.redis.publish("world:events", json.dumps(event, ensure_ascii=False, default=str))

    def budget_ok(self) -> bool:
        today = date.today().isoformat()
        if self.usage["date"] != today: self.usage = {"date": today, "calls": 0, "input_tokens": 0, "output_tokens": 0}
        return not self.budget or self.usage["input_tokens"] + self.usage["output_tokens"] < self.budget

    async def decide(self, aid: int, snapshot: dict[str, Any]) -> Action:
        own = snapshot[str(aid)]
        neighbors = [{"id": int(k), "action": v.get("action"), "habitat": v.get("habitat")} for k, v in snapshot.items() if k != str(aid) and v.get("habitat") == own.get("habitat")]
        async with self.pool.acquire() as conn:
            p = await conn.fetchrow("SELECT traits_now,attrs_now FROM personas WHERE animal_id=$1", aid)
            edges = await conn.fetch("SELECT * FROM relationships WHERE (a_id=$1 OR b_id=$1) AND (a_id=ANY($2::bigint[]) OR b_id=ANY($2::bigint[]))", aid, [n["id"] for n in neighbors] or [0])
        perception = {"state": own.get("state"), "current_traits": dict(p["traits_now"]) if p else {}, "current_attrs": dict(p["attrs_now"]) if p else {}, "neighbors": neighbors, "relationships": [dict(x) for x in edges]}
        msg = Msg(name="world", role="user", content=[TextBlock(type="text", text="当前世界感知：" + json.dumps(perception, ensure_ascii=False) + "。选择一个简短行动。")])
        reply = await self.agents[aid].reply(msg, structured_schema=Action)
        usage = reply.usage.model_dump() if reply.usage else {}
        self.usage["calls"] += 1
        self.usage["input_tokens"] += int(usage.get("input_tokens", 0) or usage.get("prompt_tokens", 0) or 0)
        self.usage["output_tokens"] += int(usage.get("output_tokens", 0) or usage.get("completion_tokens", 0) or 0)
        await self.persist_agent(aid, usage)
        return Action.model_validate(reply.structured_output)

    async def persist_agent(self, aid: int, usage: dict[str, Any] | None = None):
        agent = self.agents.get(aid)
        if not agent: return
        state = json.loads(agent.state.model_dump_json())
        await self.pool.execute("""INSERT INTO agent_states(animal_id,state,usage,updated_at) VALUES($1,$2::jsonb,$3::jsonb,now())
          ON CONFLICT(animal_id) DO UPDATE SET state=EXCLUDED.state,usage=agent_states.usage||EXCLUDED.usage,updated_at=now()""", aid, state, (usage or {}))

    async def write_event(self, actor_id: int | None, action: str, target_id: int | None = None, speech: str | None = None, delta: dict | None = None):
        row = await self.pool.fetchrow("INSERT INTO world_events(actor_id,action,target_id,speech,delta) VALUES($1,$2,$3,$4,$5::jsonb) RETURNING *", actor_id, action, target_id, speech, (delta or {}))
        event = dict(row); event["ts"] = event["ts"].isoformat()
        await self.publish(event)
        return event

    async def tick(self):
        snapshot = await self.get_snapshot()
        for aid in list(self.agents):
            if str(aid) not in snapshot: continue
            own = snapshot[str(aid)]
            state = own.setdefault("state", {})
            state["satiety"] = clamp(float(state.get("satiety", 75)) - .5, 0, 100)
            state["energy"] = clamp(float(state.get("energy", 80)) - .25, 0, 100)
            state["vigilance"] = clamp(float(state.get("vigilance", 20)) - .5, 0, 100)
            action = Action(action="sleep" if state["energy"] < 25 else random.choice(["move", "rest"]))
            if self.budget_ok():
                try: action = await self.decide(aid, snapshot)
                except Exception: pass
            own["action"] = action.action
            if action.action == "move": own["position"] = {"x": random.randint(5, 95), "y": random.randint(5, 85)}
            if action.action == "sleep": state["energy"] = clamp(state["energy"] + 12, 0, 100)
            own["updated_at"] = datetime.now(timezone.utc).isoformat()
            await self.write_event(aid, action.action, action.target_id, action.speech, {"state": state})
        await self.save_snapshot(snapshot)
        await self.snapshot_daily(snapshot)

    async def snapshot_daily(self, snapshot: dict[str, Any]):
        async with self.pool.acquire() as conn:
            for key, world in snapshot.items():
                p = await conn.fetchrow("SELECT traits_now,attrs_now FROM personas WHERE animal_id=$1", int(key))
                if p: await conn.execute("""INSERT INTO attr_snapshots(animal_id,snapshot_date,state,traits_now,attrs_now) VALUES($1,current_date,$2::jsonb,$3::jsonb,$4::jsonb)
                  ON CONFLICT(animal_id,snapshot_date) DO UPDATE SET state=EXCLUDED.state,traits_now=EXCLUDED.traits_now,attrs_now=EXCLUDED.attrs_now""", int(key), world.get("state", {}), dict(p["traits_now"]), dict(p["attrs_now"]))

    async def loop(self):
        while not self.stop.is_set():
            try: await self.tick()
            except asyncio.CancelledError: raise
            except Exception: pass
            try: await asyncio.wait_for(self.stop.wait(), self.interval)
            except asyncio.TimeoutError: pass
