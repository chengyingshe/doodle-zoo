import json
from datetime import datetime, timezone
from ..config import dynamics_daily_drift_cap, dynamics_regression_rate, dynamics_slow_band
from app.domain.core import ENVIRONMENT_RULES, apply_environment_state, clamp, state_default
from ..infra.llm import llm_json


async def settle_environment(app, aid:int,kind:str,source_event:int|None=None):
    rule=ENVIRONMENT_RULES.get(kind)
    if not rule:return
    _,growth=rule; snap=await app.state.harness.get_snapshot(); world=snap.setdefault(str(aid),state_default(await app.state.pool.fetchval("SELECT habitat FROM animals WHERE id=$1",aid) or "林地")); changes=apply_environment_state(world["state"], kind)
    growth_changes=await apply_growth(app, aid,growth,kind)
    world["updated_at"]=datetime.now(timezone.utc).isoformat(); await app.state.harness.save_snapshot(snap)
    await app.state.harness.write_event(aid,"settle_"+kind,delta={"sourceEvent":source_event,"state":changes,"growth":growth_changes})


async def apply_growth(app, aid:int,growth:dict,reason:str):
    if not growth:return {}
    p=await app.state.pool.fetchrow("SELECT traits_base,traits_now,attrs_base,attrs_now FROM personas WHERE animal_id=$1",aid); changes={}; band=dynamics_slow_band(); cap=dynamics_daily_drift_cap()
    for group in ("traits","attrs"):
        base=dict(p[group+"_base"]); now=dict(p[group+"_now"]); requested=growth.get(group,{})
        for key,delta in requested.items():
            b=float(base.get(key,{}).get("value",base.get(key,5)) if isinstance(base.get(key),dict) else base.get(key,5)); old=float(now.get(key,b)); used=await app.state.pool.fetchval("SELECT COALESCE(sum(abs((e.value->>'to')::float-(e.value->>'from')::float)),0) FROM world_events w CROSS JOIN LATERAL jsonb_each(COALESCE(w.delta->'growth'->$2,'{}'::jsonb)) e WHERE w.actor_id=$1 AND w.ts::date=current_date AND e.key=$3",aid,group,key) or 0
            allowed=max(0,cap-float(used)); new=clamp(old+clamp(float(delta),-allowed,allowed),max(0,b-band),min(10,b+band)); now[key]=round(new,3); changes.setdefault(group,{})[key]={"from":old,"to":new,"reason":reason}
        await app.state.pool.execute(f"UPDATE personas SET {group}_now=$2::jsonb,updated_at=now() WHERE animal_id=$1",aid,now)
    return changes


async def run_daily_regression(app):
    run_id = await app.state.pool.fetchval("INSERT INTO job_runs(job_name,status) VALUES('daily_growth_regression','running') RETURNING id")
    processed = changed = 0
    try:
        async with app.state.pool.acquire() as conn:
            locked = await conn.fetchval("SELECT pg_try_advisory_lock(hashtext('zoo_daily_growth_regression'))")
            if not locked:
                await conn.execute("UPDATE job_runs SET status='complete',completed_at=now(),details=$2::jsonb WHERE id=$1", run_id, {"skipped": "already_running"})
                return {"runId": run_id, "processed": 0, "changed": 0, "skipped": "already_running"}
            try:
                rows = await conn.fetch("SELECT animal_id,traits_base,traits_now,attrs_base,attrs_now FROM personas ORDER BY animal_id")
                snap = await app.state.harness.get_snapshot()
                band = dynamics_slow_band(); cap = dynamics_daily_drift_cap(); rate = dynamics_regression_rate()
                for row in rows:
                    aid = row["animal_id"]; changes = {}
                    async with conn.transaction():
                        for group in ("traits", "attrs"):
                            base = dict(row[group + "_base"]); now = dict(row[group + "_now"])
                            for key, old_value in list(now.items()):
                                base_value = base.get(key, 5)
                                b = float(base_value.get("value", 5) if isinstance(base_value, dict) else base_value); old = float(old_value)
                                used = await conn.fetchval("SELECT COALESCE(sum(abs((e.value->>'to')::float-(e.value->>'from')::float)),0) FROM world_events w CROSS JOIN LATERAL jsonb_each(COALESCE(w.delta->'growth'->$2,'{}'::jsonb)) e WHERE w.actor_id=$1 AND (w.ts AT TIME ZONE 'Asia/Shanghai')::date=(now() AT TIME ZONE 'Asia/Shanghai')::date AND e.key=$3", aid, group, key) or 0
                                allowed = max(0.0, cap - float(used)); step = clamp((b - old) * rate, -allowed, allowed)
                                new = round(clamp(old + step, max(0, b - band), min(10, b + band)), 3)
                                if new != old:
                                    now[key] = new; changes.setdefault(group, {})[key] = {"from": old, "to": new, "reason": "daily_regression"}
                            await conn.execute(f"UPDATE personas SET {group}_now=$2::jsonb,updated_at=now() WHERE animal_id=$1", aid, now)
                        state = snap.get(str(aid), {}).get("state", {})
                        current = await conn.fetchrow("SELECT traits_now,attrs_now FROM personas WHERE animal_id=$1", aid)
                        await conn.execute("""INSERT INTO attr_snapshots(animal_id,snapshot_date,state,traits_now,attrs_now) VALUES($1,(now() AT TIME ZONE 'Asia/Shanghai')::date,$2::jsonb,$3::jsonb,$4::jsonb)
                          ON CONFLICT(animal_id,snapshot_date) DO UPDATE SET state=EXCLUDED.state,traits_now=EXCLUDED.traits_now,attrs_now=EXCLUDED.attrs_now,created_at=now()""", aid, state, current["traits_now"], current["attrs_now"])
                        await conn.execute("INSERT INTO world_events(actor_id,action,delta) VALUES($1,'daily_growth_regression',$2::jsonb)", aid, {"growth": changes})
                    processed += 1; changed += bool(changes)
            finally:
                await conn.execute("SELECT pg_advisory_unlock(hashtext('zoo_daily_growth_regression'))")
        details = {"processed": processed, "changed": changed}
        await app.state.pool.execute("UPDATE job_runs SET status='complete',completed_at=now(),details=$2::jsonb WHERE id=$1", run_id, details)
        return {"runId": run_id, **details}
    except Exception as exc:
        await app.state.pool.execute("UPDATE job_runs SET status='failed',completed_at=now(),details=$2::jsonb WHERE id=$1", run_id, {"errorType": type(exc).__name__})
        raise


async def rewrite_relationship_summary(app, aid:int,bid:int,kind:str,old_affinity:float,new_affinity:float,old_trust:float,new_trust:float):
    a, b = sorted((aid, bid))
    animals = await app.state.pool.fetch("SELECT a.id,a.name,a.species,p.backstory,p.traits_now,p.attrs_now FROM animals a JOIN personas p ON p.animal_id=a.id WHERE a.id=ANY($1::bigint[]) ORDER BY a.id", [a, b])
    if len(animals) != 2: return False
    prompt = "一次重大互动改变了两只动物的关系。根据双方资料、事件类型及变化前后数值，重写这条关系边的小传。只返回JSON：summary（一句简洁中文，说明关系如何演变），kind（亲近/玩伴/敬畏/捕食本能/较劲/淡漠）。"
    payload = {"animals": [dict(x) for x in animals], "event": kind, "before": {"affinity": old_affinity, "trust": old_trust}, "after": {"affinity": new_affinity, "trust": new_trust}}
    try:
        result, _ = await llm_json([{"role":"system","content":prompt},{"role":"user","content":json.dumps(payload,ensure_ascii=False,default=str)}])
    except Exception:
        return False
    summary = str(result.get("summary") or "").strip()[:500]
    if not summary: return False
    relation_kind = str(result.get("kind") or "").strip()[:50]
    if relation_kind:
        await app.state.pool.execute("UPDATE relationships SET summary=$3,kind=$4 WHERE a_id=$1 AND b_id=$2", a, b, summary, relation_kind)
    else:
        await app.state.pool.execute("UPDATE relationships SET summary=$3 WHERE a_id=$1 AND b_id=$2", a, b, summary)
    return True
