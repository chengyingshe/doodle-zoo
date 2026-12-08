from fastapi import APIRouter, Depends, HTTPException, Request
from ..config import RELATIONSHIP_MAJOR_EVENTS, relationship_summary_threshold
from app.domain.core import PAIR_RULES, clamp, state_default
from ..domain.lifecycle import delete_animal
from ..domain.settlement import apply_growth, rewrite_relationship_summary, run_daily_regression, settle_environment
from .animals import public_animal
from .deps import get_current_admin

router = APIRouter()


@router.get("/api/v1/admin/species")
async def admin_species(request: Request, admin=Depends(get_current_admin)):
    app = request.app
    rows = await app.state.pool.fetch("""SELECT cs.*,u.email AS creator_email FROM custom_species cs
      LEFT JOIN users u ON u.id=cs.created_by_user ORDER BY cs.created_at DESC""")
    return {"items": [{**dict(row), "usageCount": row["usage_count"], "isDisabled": row["is_disabled"],
                       "createdByDevice": row["created_by_device"], "createdByUser": row["created_by_user"],
                       "createdAt": row["created_at"]} for row in rows]}


@router.post("/api/v1/admin/species/{species_id}/toggle")
async def admin_toggle_species(request: Request, species_id: int, admin=Depends(get_current_admin)):
    app = request.app
    row = await app.state.pool.fetchrow("""UPDATE custom_species SET is_disabled=NOT is_disabled
      WHERE id=$1 RETURNING id,label,is_disabled""", species_id)
    if not row: raise HTTPException(404, "找不到这个物种")
    return {"id": row["id"], "label": row["label"], "isDisabled": row["is_disabled"]}


@router.get("/api/v1/admin/animals")
async def admin_animals(request: Request, page: int = 1, page_size: int = 20, admin=Depends(get_current_admin)):
    app = request.app
    page, page_size = max(1, page), min(100, max(1, page_size))
    total = await app.state.pool.fetchval("SELECT count(*) FROM animals")
    rows = await app.state.pool.fetch("""SELECT a.*,u.email AS owner_email FROM animals a
      LEFT JOIN users u ON u.id=a.owner_user_id ORDER BY a.created_at DESC LIMIT $1 OFFSET $2""", page_size, (page-1)*page_size)
    return {"items": [public_animal(row) for row in rows], "total": total, "page": page, "pageSize": page_size}


@router.delete("/api/v1/admin/animals/{aid}")
async def admin_delete_animal(request: Request, aid: int, admin=Depends(get_current_admin)):
    app = request.app
    if not await delete_animal(app, aid):
        raise HTTPException(404, "找不到这只动物")
    return {"deleted": True, "animalId": aid}


@router.post("/api/admin/settle/daily-regression", dependencies=[Depends(get_current_admin)])
async def manual_daily_regression(request: Request):
    app = request.app
    return {"settled": True, **await run_daily_regression(app)}


@router.post("/api/admin/settle/environment/{aid}", dependencies=[Depends(get_current_admin)])
async def manual_environment(request: Request, aid:int,kind:str="sunny"):
    app = request.app
    await settle_environment(app, aid,kind); return {"settled":True,"kind":kind}


@router.post("/api/admin/settle/pair/{aid}/{bid}", dependencies=[Depends(get_current_admin)])
async def manual_pair(request: Request, aid:int,bid:int,kind:str="play"):
    app = request.app
    rule=PAIR_RULES.get(kind)
    if not rule: raise HTTPException(400,"未知互动")
    sa,sb,edge,ga,gb=rule; snap=await app.state.harness.get_snapshot()
    for x,delta in ((aid,sa),(bid,sb)):
        world=snap.setdefault(str(x),state_default(await app.state.pool.fetchval("SELECT habitat FROM animals WHERE id=$1",x) or "林地"))
        for k,d in delta.items(): world["state"][k]=clamp(float(world["state"].get(k,50))+d,0,100)
    await app.state.harness.save_snapshot(snap); ca=await apply_growth(app, aid,ga,kind); cb=await apply_growth(app, bid,gb,kind); a,b=sorted((aid,bid))
    rel=await app.state.pool.fetchrow("SELECT affinity,trust FROM relationships WHERE a_id=$1 AND b_id=$2",a,b)
    if not rel: raise HTTPException(404,"找不到关系边")
    old_affinity=float(rel["affinity"]); old_trust=float(rel["trust"])
    updated=await app.state.pool.fetchrow("UPDATE relationships SET affinity=LEAST(1,GREATEST(-1,affinity+$3)),trust=LEAST(1,GREATEST(0,trust+$4)),last_interaction_at=now() WHERE a_id=$1 AND b_id=$2 RETURNING affinity,trust",a,b,edge.get("affinity",0),edge.get("trust",0))
    magnitude=max(abs(float(updated["affinity"])-old_affinity),abs(float(updated["trust"])-old_trust)); threshold=relationship_summary_threshold()
    rewritten=False
    if magnitude >= threshold or kind in RELATIONSHIP_MAJOR_EVENTS:
        rewritten=await rewrite_relationship_summary(app, aid,bid,kind,old_affinity,float(updated["affinity"]),old_trust,float(updated["trust"]))
    await app.state.harness.write_event(aid,kind,bid,delta={"actorGrowth":ca,"targetGrowth":cb,"relationship":{**edge,"magnitude":magnitude,"summaryRewritten":rewritten}}); return {"settled":True,"summaryRewritten":rewritten}
