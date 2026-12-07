from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, Request
from ..schemas import VisitIn
from .deps import get_current_admin

router = APIRouter()


def _validate_visit(body: VisitIn):
    if not body.visitor_id or len(body.visitor_id) > 64:
        raise HTTPException(400, "visitor_id 必填且不能超过 64 个字符")
    if not body.path or not body.path.startswith("/") or body.path.startswith("/api"):
        raise HTTPException(400, "path 必须是非 /api 的公开页面路径")


async def _public_visit_stats(pool):
    row = await pool.fetchrow("""SELECT count(*) AS total_visits,
      count(*) FILTER (WHERE (created_at AT TIME ZONE 'Asia/Shanghai')::date = (now() AT TIME ZONE 'Asia/Shanghai')::date) AS today_visits
      FROM page_visits""")
    return {"total_visits": row["total_visits"], "today_visits": row["today_visits"]}


@router.post("/api/analytics/track")
async def track_visit(request: Request, body: VisitIn):
    _validate_visit(body)
    await request.app.state.pool.execute("""INSERT INTO page_visits(visitor_id,path)
      SELECT $1,$2 WHERE NOT EXISTS (
        SELECT 1 FROM page_visits WHERE visitor_id=$1 AND path=$2 AND created_at >= now() - interval '30 minutes'
      )""", body.visitor_id, body.path)
    return await _public_visit_stats(request.app.state.pool)


@router.get("/api/analytics/stats/public")
async def public_visit_stats(request: Request):
    return await _public_visit_stats(request.app.state.pool)


@router.get("/api/admin/analytics/stats", dependencies=[Depends(get_current_admin)])
async def admin_visit_stats(request: Request):
    stats = await _public_visit_stats(request.app.state.pool)
    devices_total = await request.app.state.pool.fetchval("SELECT count(*) FROM devices")
    today_visitors = await request.app.state.pool.fetchval("""SELECT count(DISTINCT visitor_id) FROM page_visits
      WHERE (created_at AT TIME ZONE 'Asia/Shanghai')::date = (now() AT TIME ZONE 'Asia/Shanghai')::date""")
    trend_rows = await request.app.state.pool.fetch("""SELECT (created_at AT TIME ZONE 'Asia/Shanghai')::date AS date,
      count(*) AS visits, count(DISTINCT visitor_id) AS visitors
      FROM page_visits
      WHERE (created_at AT TIME ZONE 'Asia/Shanghai')::date >= (now() AT TIME ZONE 'Asia/Shanghai')::date - 29
      GROUP BY 1 ORDER BY 1""")
    by_date = {row["date"]: row for row in trend_rows}
    today = await request.app.state.pool.fetchval("SELECT (now() AT TIME ZONE 'Asia/Shanghai')::date")
    daily_trend = []
    for offset in range(29, -1, -1):
        day = today - timedelta(days=offset)
        row = by_date.get(day)
        daily_trend.append({"date": day.isoformat(), "visits": row["visits"] if row else 0, "visitors": row["visitors"] if row else 0})
    top_rows = await request.app.state.pool.fetch("SELECT path,count(*) AS visits FROM page_visits GROUP BY path ORDER BY visits DESC,path LIMIT 10")
    return {"devices_total": devices_total, **stats, "today_visitors": today_visitors,
            "daily_trend": daily_trend, "top_pages": [dict(row) for row in top_rows]}
