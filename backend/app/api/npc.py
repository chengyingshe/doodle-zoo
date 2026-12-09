"""Public NPC panels plus the visitor-scoped streaming director endpoint."""
from datetime import date
from contextlib import aclosing
import json
import os

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Literal

from world_harness.cognition.director import allow_chat, visitor_scope
from app.world.domain_pack.cognition import CHAT_WINDOW, CHAT_WINDOW_LIMIT

from ..domain.npc import director
def game_time():
    import time
    from datetime import timedelta
    epoch=1767225600; minutes=int((time.time()-epoch)*12//60); days,minute=divmod(minutes,1440)
    return {'day':(date(2026,1,1)+timedelta(days=days)).isoformat(),'hhmm':f'{minute//60:02d}:{minute%60:02d}'}
from ..domain.interactions import DETAILS, PARTICIPANTS, public_event
from ..domain.npc import ROLE_IDS
from app.domain.weather import weather_state

router = APIRouter(prefix='/api')

class Message(BaseModel):
    role: Literal['user','assistant']
    content: str = Field(min_length=1, max_length=2000)


class Chat(BaseModel):
    messages: list[Message] = Field(min_length=1, max_length=12)


@router.get('/world/npcs/{role}')
async def panel(request: Request, role: str):
    if role not in ROLE_IDS:
        raise HTTPException(404, '找不到这位管理员')
    clock = game_time()
    rows = await request.app.state.pool.fetch(f'''SELECT {DETAILS} FROM interaction_events e {PARTICIPANTS}
        WHERE e.actor_type='npc' AND e.actor_id=$1 AND e.game_day=$2 ORDER BY e.id DESC LIMIT 30''',
        ROLE_IDS[role], date.fromisoformat(clock['day']))
    return {'day': clock['day'], 'events': [public_event(row) for row in rows]}


def frame(**payload):
    return 'data: ' + json.dumps(payload, ensure_ascii=False) + '\n\n'


@router.post('/world/npcs/director/chat')
async def chat(request: Request, body: Chat):
    history = [{'role': m.role, 'content': m.content.strip()} for m in body.messages]
    if not all(m['content'] for m in history) or history[-1]['role'] != 'user':
        raise HTTPException(422, '请先写下要对园长说的话。')
    state = request.app.state
    # Trust only the ASGI server's validated socket/proxy address.
    scope = visitor_scope(getattr(request.client, 'host', None), os.getenv('JWT_SECRET', ''))
    limited = unavailable = False
    try:
        limited = not await allow_chat(state.redis, f'npc:chat:rate:{scope}', limit=CHAT_WINDOW_LIMIT, seconds=CHAT_WINDOW)
    except Exception:
        unavailable = True  # fail closed, without a paid call
    if limited:
        return StreamingResponse(iter([frame(content='先歇一会儿吧，跟园长说话太频繁啦。', replace=True, reason='rate', feed=True), 'data: [DONE]\n\n']),
                                 status_code=429, media_type='text/event-stream', headers={'Retry-After':'600', 'Cache-Control':'no-store'})

    async def stream():
        yield ': connected\n\n'
        try:
            if unavailable:
                raise RuntimeError('rate store unavailable')
            clock = game_time()
            day = date.fromisoformat(clock['day'])
            context = await director.summary(state.pool, await state.harness.get_snapshot(), day, clock['hhmm'], weather_state(day))
            async with aclosing(director.answer(state.pool, 'chat', director.messages(context, history), director.FALLBACK, scope)) as answer:
                async for content, replace, reason in answer:
                    yield frame(content=content, replace=replace, reason=reason, feed=bool(reason))
        except Exception:
            yield frame(content=director.FALLBACK, replace=True, reason='failure', feed=True)
        yield 'data: [DONE]\n\n'

    return StreamingResponse(stream(), media_type='text/event-stream', headers={'Cache-Control':'no-store','X-Accel-Buffering':'no'})
