"""Theater observation records. Never feed these rows back into the simulation."""
import logging
from world_harness.events import EventBus, persist_batch, publish_batch

from ..world.domain_pack import NPC_NAMES, NPC_TEMPLATES, RETENTION, TEMPLATES

log = logging.getLogger(__name__)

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


_INSERT_BATCH = '''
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
'''


async def persist(pool, clock, batch, *, details=False, strict=False):
    query = _INSERT_BATCH + (f'SELECT {DETAILS} FROM inserted e {PARTICIPANTS} ORDER BY e.id'
                             if details else 'SELECT * FROM inserted ORDER BY id')
    return await persist_batch(pool, clock, batch, query, RETENTION, strict=strict, log=log)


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
    await publish_batch(EventBus(redis, 'world:events'), rows, public_event,
                        envelope='interaction_batch', log=log)
