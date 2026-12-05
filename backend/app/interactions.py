"""Theater observation records. Never feed these rows back into the simulation."""
from datetime import date
import logging

log = logging.getLogger(__name__)
RETENTION = 2000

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


async def persist(pool, clock, batch):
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
              params jsonb, affinity_delta double precision
            )) WITH ORDINALITY AS x
            ORDER BY x.ordinality
          )
          INSERT INTO interaction_events
            (id, game_day, game_hhmm, event_type, actor_id, target_id, habitat,
             template_key, params, affinity_delta)
          OVERRIDING SYSTEM VALUE
          SELECT id, $2::date, $3, event_type, actor_id, target_id, habitat,
                 event_type || ':' || ((hashint8(id)::bigint & 2147483647) % 3), params, affinity_delta
          FROM incoming RETURNING *
        ''', batch, date.fromisoformat(clock['day']), clock['hhmm'], RETENTION - len(batch))
    except Exception:
        # Observability failure must not block (or retry) a committed action.
        log.exception('Failed to persist interaction observation batch')
        return []


def render(row, actor, target=None):
    event_type, variant = row['template_key'].split(':')
    params = dict(row['params'])
    params.update(actor=actor, target=target or '伙伴', company=f'，见到了{target}' if target else '',
                  bonus='还收获了一颗金橡果！' if params.get('golden_acorn') else '')
    return TEMPLATES[event_type][int(variant)].format(**params)
