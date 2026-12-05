"""Theater observation records. Never feed these rows back into the simulation."""
from datetime import date
import logging
import json

log = logging.getLogger(__name__)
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


def observation(event_type, aid, own, *, target=None, delta=None, **params):
    return {'event_type': event_type, 'actor_id': aid, 'target_id': target,
            'habitat': own.get('habitat') or '', 'params': params, 'affinity_delta': delta}


def arrived(batch, aid, own, activity, snapshot):
    """Observe an actual leisure stop, not merely choosing a scheduled intent."""
    if activity == 'groom':
        batch.append(observation('groom', aid, own))
    elif activity == 'visit':
        batch.append(observation('visit', aid, own))
    elif activity in {'friend', 'social'}:
        target = own.get('targetId')
        peer = snapshot.get(str(target))
        if peer and peer.get('action') != 'sleep':
            x, y = own['tile']
            px, py = peer.get('pos') or peer['tile']
            if (x-px)**2 + (y-py)**2 <= 9:
                batch.append(observation('visit', aid, own, target=target))


def craft_observation(event, own):
    from .workshop import ITEMS, RECIPES
    recipe = event['recipe']
    return observation('craft_done', event['animalId'], own, item=ITEMS[recipe]['label'],
                       recipe=recipe, tier=RECIPES[recipe]['tier'], golden_acorn=bool(event['byproduct']))


async def persist(pool, clock, batch, *, details=False, strict=False):
    if not batch:
        return []
    batch = batch[-RETENTION:]
    # All live producers flush under the existing world snapshot lock; the
    # cutoff refers to the pre-insert snapshot of this one SQL statement.
    try:
        return await pool.fetch('''
          WITH cutoff AS (
            SELECT id FROM interaction_events ORDER BY id DESC OFFSET $4 LIMIT 1
          ), prune AS (
            DELETE FROM interaction_events WHERE id <= (SELECT id FROM cutoff)
          ), incoming AS (
            SELECT x.*, nextval(pg_get_serial_sequence('interaction_events', 'id')) AS id
            FROM ROWS FROM (jsonb_to_recordset($1::jsonb) AS (
              event_type text, actor_id bigint, target_id bigint, habitat text,
              params jsonb, affinity_delta double precision, actor_type text, variant int
            )) WITH ORDINALITY AS x
            ORDER BY x.ordinality
          ), inserted AS (
          INSERT INTO interaction_events
            (id, game_day, game_hhmm, event_type, actor_id, target_id, habitat,
             template_key, params, affinity_delta, actor_type)
          OVERRIDING SYSTEM VALUE
          SELECT id, $2::date, $3, event_type, actor_id, target_id, habitat,
                 event_type || ':' || COALESCE(variant, ((hashint8(id)::bigint & 2147483647) % 3)),
                 params, affinity_delta, COALESCE(actor_type,'animal')
          FROM incoming RETURNING *
          )
        ''' + (f'SELECT {DETAILS} FROM inserted e {PARTICIPANTS} ORDER BY e.id'
               if details else 'SELECT * FROM inserted ORDER BY id'), batch, date.fromisoformat(clock['day']), clock['hhmm'], RETENTION - len(batch))
    except Exception:
        if strict:
            raise
        # Observability failure must not block (or retry) a committed action.
        log.exception('Failed to persist interaction observation batch')
        return []


def render(row, actor, target=None):
    event_type, variant = row['template_key'].split(':')
    params = dict(row['params'])
    params.update(actor=actor, target=target or '伙伴', company=f'，见到了{target}' if target else '',
                  bonus='还收获了一颗金橡果！' if params.get('golden_acorn') else '')
    return (NPC_TEMPLATES.get(event_type) or TEMPLATES[event_type])[int(variant)].format(**params)


PARTICIPANTS = '''
    LEFT JOIN animals a ON e.actor_type='animal' AND e.actor_id=a.id AND a.birth_status='born'
    LEFT JOIN animals b ON e.target_id=b.id AND b.birth_status='born'
    JOIN LATERAL (SELECT 1 WHERE a.id IS NOT NULL OR e.actor_type='npc') visible ON true
'''
DETAILS = '''e.*, a.name actor_name, a.species actor_species,
    a.species_label actor_species_label, a.habitat actor_habitat,
    b.name target_name, b.species target_species, b.species_label target_species_label,
    b.habitat target_habitat'''


def public_event(row):
    def animal(side):
        name = row[f'{side}_name']
        if name is None:
            return None
        return {'id': row[f'{side}_id'], 'name': name, 'species': row[f'{side}_species'],
                'species_label': row[f'{side}_species_label'], 'habitat': row[f'{side}_habitat']}

    actor = (dict(id=row['actor_id'], name=NPC_NAMES[row['actor_id']], species='npc', habitat=row['habitat'])
             if row['actor_type'] == 'npc' else animal('actor'))
    return {**{key: row[key] for key in ('id', 'created_at', 'game_day', 'game_hhmm', 'event_type',
                'actor_type', 'actor_id', 'target_id', 'habitat', 'template_key', 'params', 'affinity_delta')},
            'actor': actor, 'target': animal('target'),
            'text': render(row, actor['name'], row['target_name'] or row['params'].get('target_name'))}


async def flush(pool, redis, clock, batch):
    rows = await persist(pool, clock, batch, details=True)
    await publish_rows(redis, rows)


async def publish_rows(redis, rows):
    if not rows:
        return
    # Only one publication for the whole batch; the SSE bridge fans it out
    # as individually named frames on the existing subscriber connection.
    try:
        await redis.publish('world:events', json.dumps({'type': 'interaction_batch',
            'events': [public_event(row) for row in rows]}, ensure_ascii=False, default=str))
    except Exception:
        log.exception('Failed to publish interaction observations; REST can recover them')
