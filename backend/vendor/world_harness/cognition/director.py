"""Budget reservation, usage auditing, and narrative response streaming."""
import asyncio
import json
import logging
import os
import re

from dataclasses import dataclass
import hashlib
import hmac
from ipaddress import ip_address
from uuid import uuid4

from .gateway import LlmUnavailable

log = logging.getLogger(__name__)


class Director:
    """Public deterministic briefing interface for hosts without an LLM."""
    def briefing(self, events, labels=None):
        labels = labels or {}
        return '；'.join(f"{public_label(event.get('resident'))} {labels.get(event.get('activity'), event.get('activity'))}"
                         for event in events)


@dataclass(frozen=True)
class DirectorLimits:
    briefing: int = 12
    comment: int = 6
    chat: int = 300
    ip: int = 40
    cycle: int = 1

    def __post_init__(self):
        for value, ceiling in zip((self.briefing, self.comment, self.chat, self.ip, self.cycle),
                                  (12, 6, 300, 40, 1), strict=True):
            if type(value) is not int or not 0 <= value <= ceiling:
                raise ValueError('invalid director limit')


async def reserve(pool, kind, ip_key=None, *, limits, cycle=None):
    """Rollback all increments if any cap is full; commit audit before network IO."""
    class Exhausted(Exception):
        pass
    try:
        async with pool.acquire() as conn, conn.transaction():
            today = await conn.fetchval("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Shanghai')::date")
            if kind not in ('briefing', 'comment', 'chat'):
                raise ValueError('unknown narrative kind')
            scopes = [(today, kind, getattr(limits, kind))]
            if kind == 'briefing':
                if cycle is None:
                    raise ValueError('briefing requires a stable cycle identifier')
                # The counter key does not reset with the wall-clock day.
                key = hashlib.sha256(str(cycle).encode()).hexdigest()
                scopes.append((today, 'cycle:briefing:' + key, limits.cycle))
            if kind == 'chat':
                scopes.append((today, 'ip:' + (ip_key or 'unknown'), limits.ip))
            for day, scope, limit in scopes:
                if not limit:
                    raise Exhausted
                if scope.startswith('cycle:'):
                    # Serialize the same cycle on either side of real midnight.
                    await conn.execute('SELECT pg_advisory_xact_lock(hashtextextended($1,0))', scope)
                    if await conn.fetchval('SELECT 1 FROM npc_ai_quota WHERE scope=$1 LIMIT 1', scope):
                        raise Exhausted
                if not await conn.fetchval('''INSERT INTO npc_ai_quota(real_day,scope,used) VALUES($1,$2,1)
                    ON CONFLICT(real_day,scope) DO UPDATE SET used=npc_ai_quota.used+1
                    WHERE npc_ai_quota.used<$3 RETURNING used''', day, scope, limit):
                    raise Exhausted
            return await conn.fetchval("INSERT INTO npc_ai_audit(kind,attempted,reason) VALUES($1,true,'interrupted') RETURNING id", kind)
    except Exhausted:
        return None


async def audit(pool, kind, audit_id, reason, usage=None):
    if audit_id is None:
        await pool.execute('INSERT INTO npc_ai_audit(kind,attempted,reason) VALUES($1,false,$2)', kind, reason)
    else:
        def count(key):
            value = (usage or {}).get(key)
            return value if type(value) is int and 0 <= value <= 2147483647 else None
        await pool.execute('''UPDATE npc_ai_audit SET fallback=$2,reason=$3,prompt_tokens=$4,completion_tokens=$5
            WHERE id=$1''', audit_id, reason != 'ok', reason, count('prompt_tokens'), count('completion_tokens'))


def settings():
    """Resolve the shared LLM channel."""
    base = (os.getenv('LLM_BASE_URL') or '').strip()
    key = (os.getenv('LLM_API_KEY') or '').strip()
    model = (os.getenv('LLM_MODEL') or '').strip()
    if not base or not key or not model:
        return None
    return (base.rstrip('/'), key, model)


async def relay(messages, streaming, config, *, timeout):
    import httpx
    base, key, model = config
    payload = dict(model=model, messages=messages, max_tokens=1024 if streaming else 512, stream=streaming)
    if streaming:
        payload['stream_options'] = {'include_usage': True}
    async with httpx.AsyncClient(timeout=timeout, trust_env=False, headers={'Authorization': f'Bearer {key}'}) as client:
        async with client.stream('POST', base + '/chat/completions', json=payload) as response:
            response.raise_for_status()
            if not streaming:
                doc = json.loads(await response.aread())
                yield doc['choices'][0]['message']['content'], doc.get('usage')
                return
            finished = False
            async for line in response.aiter_lines():
                if not line.startswith('data:'):
                    continue
                data = line[5:].strip()
                if data == '[DONE]':
                    finished = True
                    break
                doc = json.loads(data)
                if 'error' in doc:
                    raise LlmUnavailable('provider-error')
                choice = (doc.get('choices') or [{}])[0]
                yield (choice.get('delta') or {}).get('content'), doc.get('usage')
            if not finished:
                raise ValueError('truncated-stream')


async def answer(pool, kind, prompts, fallback, ip_key=None, *, settings, reserve, relay, timeout):
    """Yield (text, replace, fallback_reason); final frame on all ordinary failures."""
    import httpx

    audit_id = usage = None
    reason = 'interrupted'
    config = settings()
    try:
        if config is None:
            reason = 'unconfigured'
        elif (audit_id := await reserve(pool, kind, ip_key)) is None:
            reason = 'budget'
        else:
            output = ''
            stream = relay(prompts, kind == 'chat', config)
            deadline = asyncio.get_running_loop().time() + timeout
            try:
                while True:
                    try:
                        text, tokens = await asyncio.wait_for(anext(stream), max(0, deadline - asyncio.get_running_loop().time()))
                    except StopAsyncIteration:
                        break
                    if isinstance(tokens, dict):
                        usage = tokens
                    if text:
                        if not isinstance(text, str) or len(output) + len(text) > 4000:
                            raise ValueError('invalid-output')
                        output += text
                        if kind == 'chat':
                            yield text, False, None
            finally:
                await stream.aclose()
            if not output.strip():
                raise ValueError('empty-output')
            if kind != 'chat':
                output = output.strip()
                sentences = re.findall(r'[^。！？]+[。！？]?', output)
                if len(output) > 400 or not re.search('[一-鿿]', output) or len(sentences) not in (range(2,5) if kind == 'briefing' else range(1,2)):
                    raise ValueError('invalid-output')
            reason = 'ok'
    except (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException):
        reason = 'timeout'
    except Exception as exc:
        reason = 'failure'
        log.warning('Director %s failed: %s', kind, type(exc).__name__)
    finally:
        try:
            await asyncio.shield(audit(pool, kind, audit_id, reason, usage))
        except Exception as exc:
            log.warning('Director audit write failed: %s', type(exc).__name__)
    if reason != 'ok':
        yield fallback, True, reason
    elif kind != 'chat':
        yield output, False, None


async def usage_today(pool):
    return [dict(r) for r in await pool.fetch('''SELECT kind,count(*) FILTER(WHERE attempted) calls,
        count(*) FILTER(WHERE fallback) fallbacks, sum(prompt_tokens) prompt_tokens, sum(completion_tokens) completion_tokens,
        count(*) FILTER(WHERE attempted AND (prompt_tokens IS NULL OR completion_tokens IS NULL)) AS usage_unknown
        FROM npc_ai_audit WHERE started_at >= date_trunc('day', now() AT TIME ZONE 'Asia/Shanghai') AT TIME ZONE 'Asia/Shanghai'
        GROUP BY kind ORDER BY kind''')]


def public_label(value):
    """Bound public labels and elide accidental contact information."""
    return re.sub(r'\S*@\S*|https?://\S+|\d{7,}', '…', str(value or '')[:120], flags=re.I).strip()


def public_fields(record, *, labels=(), numbers=()):
    """Select only declared public fields; never forward the source object."""
    return {**{key: public_label(record.get(key)) for key in labels},
            **{key: round(value) for key in numbers
               if isinstance(value := record.get(key), (float, int))}}


_RATE_LIMIT = """
local t=redis.call('TIME')
local now=t[1]*1000000+t[2]
redis.call('ZREMRANGEBYSCORE',KEYS[1],'-inf',now-ARGV[2]*1000000)
if redis.call('ZCARD',KEYS[1]) >= tonumber(ARGV[3]) then return 0 end
redis.call('ZADD',KEYS[1],now,ARGV[1])
redis.call('EXPIRE',KEYS[1],ARGV[2])
return 1
"""


def visitor_scope(host, secret):
    try:
        addr = ip_address(host)
        ip = str(getattr(addr, 'ipv4_mapped', None) or addr)
    except ValueError:
        ip = 'unknown'
    return hmac.new(secret.encode(), ip.encode(), hashlib.sha256).hexdigest()


async def allow_chat(redis, key, *, limit=20, seconds=600):
    if not 0 <= limit <= 20 or seconds < 600:
        raise ValueError('invalid chat window')
    return bool(await redis.eval(_RATE_LIMIT, 1, key, uuid4().hex, seconds, limit))
