#!/usr/bin/env python3
"""brief2 real-tick acceptance, never a synthetic production model.

Run in an existing Python runtime image on the isolated Docker network, mounting
backend read-only on PYTHONPATH. DATABASE_URL/REDIS_URL must name the r5 isolated
services. --fixture exports once, then reuses the same DB rows and snapshot.
Each process uses rollback-only private SQL schema and empty Redis DB 14.
Run experiment/control sequentially, then candidate-perf/baseline-perf with the
same fixture, seed and epoch; --compare produces explicit gate results.
Baseline backend must be an untouched git archive of v1.12.0. --baseline-harness
provides its harness.py for the control group's unmodified fallback_plan only.
No build, browser, agents, cognition, external API or production service needed.
"""
import argparse
import asyncio
import contextlib
import copy
import hashlib
import importlib
import io
import json
import math
import os
from pathlib import Path
import random
import statistics
import sys
import time
import traceback
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit
from unittest.mock import patch

REAL_DATETIME = datetime
DEFAULT_SEED = 1130
EPOCH = 1767225600  # game midnight, fixed before observing results


def require(value, message):
    if not value:
        raise AssertionError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


class Pool:
    def __init__(self, conn):
        self.conn = conn

    @contextlib.asynccontextmanager
    async def acquire(self):
        yield self.conn

    def __getattr__(self, name):
        return getattr(self.conn, name)


def quote(name):
    return '"' + name.replace('"', '""') + '"'


async def private_fixture(conn, fixture_path, backend):
    """Copy isolated rows into indexed private tables; never write public tables.

    LIKE copies checks/indexes, not foreign keys/triggers. Both versions use this
    identical adapter; performance is not a production connection-pool benchmark.
    All sequence defaults are replaced, including serial craft/event IDs.
    """
    schema = 'brief2_' + str(os.getpid())
    await conn.execute('CREATE SCHEMA ' + quote(schema))
    await conn.execute('SET LOCAL search_path TO ' + quote(schema) + ',pg_catalog')
    tables = [r[0] for r in await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")]
    fixture = json.loads(fixture_path.read_text()) if fixture_path.exists() else None
    rows = fixture['tables'] if fixture else {}
    for table in tables:
        q = quote(table)
        await conn.execute(f'CREATE TABLE {q} (LIKE public.{q} INCLUDING ALL)')
        if not fixture:
            rows[table] = json.loads(await conn.fetchval(f"SELECT COALESCE(json_agg(t),'[]'::json)::text FROM (SELECT * FROM public.{q} ORDER BY 1) t"))
        require(table in rows or table in {'animal_inventory_version', 'gather_stats_daily', 'help_gather_log'}, 'Fixture schema changed: ' + table)
        if rows.get(table):
            # A concurrent candidate migration may add columns after fixture export.
            # Omitted fixture columns must use table defaults, never explicit NULL.
            columns = ','.join(quote(k) for k in rows[table][0])
            await conn.execute(f'INSERT INTO {q} ({columns}) SELECT {columns} FROM json_populate_recordset(NULL::{q}, $1::json)', json.dumps(rows[table]))
        for col in await conn.fetch("SELECT column_name,column_default FROM information_schema.columns WHERE table_schema=$1 AND table_name=$2", schema, table):
            if col['column_default'] and 'nextval(' in col['column_default']:
                seq = quote(table + '_' + col['column_name'] + '_private_seq')
                maximum = await conn.fetchval(f'SELECT COALESCE(max({quote(col["column_name"])}),0)+1 FROM {q}')
                await conn.execute(f'CREATE SEQUENCE {seq} START WITH {max(1, maximum)}')
                await conn.execute(f"ALTER TABLE {q} ALTER COLUMN {quote(col['column_name'])} SET DEFAULT nextval('{schema}.{seq}')")
    # Apply candidate revision only inside private schema, never to public.
    migration = backend / 'migrations/019_workshop_revision.sql'
    if migration.exists():
        sql = migration.read_text().replace('BEGIN;', '').replace('COMMIT;', '')
        await conn.execute(sql)
    # Application SQL now() follows the very same simulated epoch. CURRENT_DATE
    # remains database real date (disclosed), as do Redis TTLs.
    await conn.execute("CREATE FUNCTION now() RETURNS timestamptz LANGUAGE sql STABLE AS $$ SELECT to_timestamp(current_setting('brief2.epoch')::double precision) $$")
    for table in ('animal_inventory', 'animal_inventory_version', 'craft_log', 'gather_stats_daily', 'daily_plans', 'animal_exp_events', 'world_events'):
        if await conn.fetchval('SELECT to_regclass($1)', table):
            await conn.execute('DELETE FROM ' + quote(table))
    return fixture, rows, schema


async def run(args, result):
    db = urlsplit(os.environ.get('DATABASE_URL', ''))
    rd = urlsplit(os.environ.get('REDIS_URL', ''))
    require(db.hostname == 'zoo-v1110-r5-db' and db.scheme in ('postgres', 'postgresql'), 'Isolated DB hostname required')
    require(rd.hostname == 'zoo-v1110-r5-redis' and rd.scheme == 'redis', 'Isolated Redis hostname required')
    require(not db.query and not db.fragment and not rd.query and not rd.fragment, 'URL overrides forbidden')
    mem = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())
    free = os.statvfs(Path(args.output).parent)
    result['preflight'] = {'memoryKiB': int(mem['MemAvailable'].split()[0]), 'diskFreeBytes': free.f_bavail * free.f_frsize}
    require(result['preflight']['memoryKiB'] >= 600*1024, 'Memory below 600 MiB')
    require(result['preflight']['diskFreeBytes'] >= 1024**3, 'Disk below 1 GiB')
    evidence_bytes = sum(p.stat().st_size for p in Path(args.output).parent.rglob('*') if p.is_file())
    require(evidence_bytes < 5*1024**3, 'Evidence exceeds 5 GiB')
    import asyncpg
    from redis.asyncio import Redis
    import app.harness as hm
    from app.world import spawn_state
    backend = Path(hm.__file__).resolve().parents[1]
    result['sourceHashes'] = {str(p.relative_to(backend)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(backend.rglob('*.py'))}
    result['configHashes'] = {str(p.relative_to(backend)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(backend.rglob('*.json'))}
    for name in ('legacy', 'world', 'world_runtime', 'event_runtime', 'planting', 'growth', 'progression', 'visitor_presence', 'workshop'):
        try:
            importlib.import_module('app.' + name)
        except ModuleNotFoundError as exc:
            if exc.name != 'app.' + name:
                raise
    workshop = sys.modules.get('app.workshop')
    clock = [EPOCH]
    class FrozenDatetime(REAL_DATETIME):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(clock[0], tz)
        @classmethod
        def utcnow(cls):
            return cls.fromtimestamp(clock[0], timezone.utc).replace(tzinfo=None)
    llm_calls = []
    async def forbidden(*a, **kw):
        llm_calls.append(1)
        raise AssertionError('LLM/cognition forbidden')
    async def disabled(*a, **kw):
        return False
    conn = await asyncpg.connect(os.environ['DATABASE_URL'])
    redis = Redis.from_url(urlunsplit(rd._replace(path='/14')), decode_responses=True)
    tx = conn.transaction(isolation='repeatable_read')
    owned = False
    started_wall = time.perf_counter()
    try:
        # Serialize with other runs of this entrypoint; never flush an existing DB.
        require(await redis.dbsize() == 0, 'Redis DB14 occupied; refusing overwrite')
        owned = bool(await redis.set('brief2:owner', str(os.getpid()), nx=True))
        require(owned, 'Redis DB14 already claimed')
        await tx.start()
        fixture, rows, schema = await private_fixture(conn, Path(args.fixture), backend)
        for typ in ('json', 'jsonb'):
            await conn.set_type_codec(typ, encoder=json.dumps, decoder=json.loads, schema='pg_catalog')
        await conn.execute("SELECT set_config('brief2.epoch',$1,true)", str(clock[0]))
        os.environ.update(LLM_API_KEY='disabled', LLM_BASE_URL='http://127.0.0.1:1', LLM_MODEL='disabled')
        random.seed(args.seed)
        h = hm.AnimalHarness(Pool(conn), redis)
        animals = {r['id']: dict(r) for r in await conn.fetch("SELECT * FROM animals WHERE birth_status='born' ORDER BY id")}
        require(len(animals) == 40, f'Expected 40 animals, found {len(animals)}')
        h.agents = dict.fromkeys(animals)
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch('time.time', lambda: clock[0]))
            for name, module in list(sys.modules.items()):
                if name.startswith('app.') and module:
                    if getattr(module, 'datetime', None) is REAL_DATETIME:
                        stack.enter_context(patch.object(module, 'datetime', FrozenDatetime))
                    if hasattr(module, 'llm_json'):
                        stack.enter_context(patch.object(module, 'llm_json', forbidden))
            stack.enter_context(patch.object(h, 'reflect', forbidden))
            stack.enter_context(patch.object(h, 'add_agent', forbidden))
            if args.mode == 'control':
                require(workshop is not None, 'Control requires candidate backend')
                # Execute precisely the baseline function, not guessed replacement slots.
                import ast
                source = Path(args.baseline_harness).read_text()
                tree = ast.parse(source)
                node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'fallback_plan')
                namespace = dict(vars(hm))
                exec(compile(ast.Module(body=[node], type_ignores=[]), args.baseline_harness, 'exec'), namespace)
                stack.enter_context(patch.object(hm, 'fallback_plan', namespace['fallback_plan']))
                stack.enter_context(patch.object(workshop, 'tick', disabled))
                stack.enter_context(patch.object(workshop, 'consume', disabled))
            snapshot = copy.deepcopy(fixture['snapshot']) if fixture else {
                str(aid): {**spawn_state(animal), 'habitat': animal['habitat'],
                           'state': {'satiety': 90, 'energy': 90, 'mood': 80, 'vigilance': 10},
                           'action': 'rest', 'inventory': {'bag': {}, 'collection': {}, 'version': 0}, 'crafting': None}
                for aid, animal in animals.items()}
            # RNG consumption when fixture was first generated must not shift runtime.
            random.seed(args.seed)
            if not fixture:
                fixture = {'tables': rows, 'snapshot': snapshot, 'seed': args.seed, 'epoch': EPOCH}
                Path(args.fixture).write_text(json.dumps(fixture, ensure_ascii=False, default=str))
            result['fixtureHash'] = digest(fixture)
            result['initialSnapshotHash'] = digest(snapshot)
            async with redis.lock('lock:world:snapshot', timeout=60):
                await h.save_snapshot(snapshot)
            ticks = args.ticks or (1005 if args.mode == 'perf' else math.ceil(4*86400/(12*h.interval)))
            require(args.mode == 'perf' or ticks*h.interval*12 == 4*86400, 'Need exactly four full game days')
            require(args.mode != 'perf' or ticks-args.warmup >= 1000, 'Need 1000 measured ticks')
            metrics = {'decaySum': 0., 'decayCount': 0, 'forageChoices': 0, 'choices': 0, 'hungerChoices': 0, 'decayMismatches': 0}
            daily_core = {}
            day_metrics = None
            decay_by_action = {}
            original_choose = h.choose_activity
            before_states = []
            def choose(planned, state):
                selected = original_choose(planned, state)
                metrics['choices'] += 1
                metrics['forageChoices'] += int(selected == 'forage')
                metrics['hungerChoices'] += int(state['satiety'] < 35)
                if day_metrics is not None:
                    day_metrics['choices'] += 1
                    day_metrics['forageChoices'] += int(selected == 'forage')
                if before_states:
                    old = before_states.pop(0)
                    action = old.get('action')
                    actual = float(old['state']['satiety']) - float(state['satiety'])
                    expected = min(float(old['state']['satiety']), .4 if action == 'sleep' else 1.6 if action == 'move' else 1.2)
                    metrics['decaySum'] += actual
                    metrics['decayCount'] += 1
                    if day_metrics is not None:
                        day_metrics['decayCount'] += 1
                        day_metrics['decaySum'] += actual
                    metrics['decayMismatches'] += int(abs(actual-expected) > 1e-7)
                    bucket = decay_by_action.setdefault(str(action), {'count': 0, 'sum': 0.})
                    bucket['count'] += 1
                    bucket['sum'] += actual
                return selected
            stack.enter_context(patch.object(h, 'choose_activity', choose))
            refill = {'calls': 0, 'pointChecks': 0, 'nonFullChecks': 0, 'mismatches': [], 'negativeStock': []}
            if workshop:
                original_resource = workshop.resource_state
                def resource(previous=None, now=None):
                    current = clock[0] if now is None else now
                    output = original_resource(previous, now)
                    old = {p['id']: p for p in (previous.values() if isinstance(previous, dict) else previous or [])}
                    refill['calls'] += 1
                    for p in output:
                        refill['pointChecks'] += 1
                        if p['stock'] < 0:
                            refill['negativeStock'].append(copy.deepcopy(p))
                        if p['id'] in old:
                            prior = old[p['id']]
                            steps = max(0, math.floor((current-prior['refilledAt'])/180))
                            expected = min(5, prior['stock']+steps)
                            refill['nonFullChecks'] += int(prior['stock'] < 5)
                            if p['stock'] != expected or abs(p['refilledAt']-(prior['refilledAt']+steps*180)) > 1e-6:
                                refill['mismatches'].append({'prior': copy.deepcopy(prior), 'actual': copy.deepcopy(p), 'epoch': current})
                    return output
                stack.enter_context(patch.object(workshop, 'resource_state', resource))
            edge_sql = 'SELECT count(*) FROM relationships WHERE affinity>0'
            edge_start = await conn.fetchval(edge_sql)
            timings = []
            diagnostic = {'byAnimalDay': {}, 'events': {}, 'timeline': [],
                          'resourceFailures': {}, 'targetSwitches': 0}
            last_targets = {}
            active, waiting = {}, {}
            if workshop and args.mode == 'experiment':
                station_assignment = workshop.station_assignment

                def observe_queue(snapshot):
                    assignments, queue = station_assignment(snapshot)
                    waiting.setdefault(hm.game_time()['day'], set()).update(map(int, queue))
                    return assignments, queue

                stack.enter_context(patch.object(workshop, 'station_assignment', observe_queue))
            def record_workshop(aid, event, details):
                day = hm.game_time()['day']
                hhmm = hm.game_time()['hhmm']
                key = f'{day}:{aid}'
                row = diagnostic['byAnimalDay'].setdefault(key, {'day': day, 'animalId': aid,
                    'events': {}, 'targets': {}, 'recipes': {}, 'blockedReasons': {},
                    'firstEventAt': {}})
                row['events'][event] = row['events'].get(event, 0)+1
                row['firstEventAt'].setdefault(event, hhmm)
                diagnostic['events'][event] = diagnostic['events'].get(event, 0)+1
                target = details.get('target')
                if target:
                    row['targets'][target] = row['targets'].get(target, 0)+1
                    if aid in last_targets and last_targets[aid] != target:
                        diagnostic['targetSwitches'] += 1
                    last_targets[aid] = target
                recipe = details.get('recipe')
                if recipe:
                    row['recipes'][recipe] = row['recipes'].get(recipe, 0)+1
                reason = details.get('reason')
                if reason:
                    row['blockedReasons'][reason] = row['blockedReasons'].get(reason, 0)+1
                    if reason == 'no_resource':
                        diagnostic['resourceFailures'][day] = diagnostic['resourceFailures'].get(day, 0)+1
                if event in {'gather_success', 'gather_blocked', 'craft_admitted', 'craft_complete', 'craft_blocked'}:
                    diagnostic['timeline'].append({'day': day, 'hhmm': hhmm, 'animalId': aid,
                                                   'event': event, **details})
            h._workshop_diagnostic = record_workshop
            result.update(tickSeconds=timings, core=metrics, decayByAction=decay_by_action,
                          refill=refill, diagnostic=diagnostic, daily={})
            samples_path = Path(args.output).with_suffix('.ticks.jsonl')
            with samples_path.open('w') as samples, Path(args.output).with_suffix('.diagnostics.log').open('w') as diagnostics:
                for index in range(ticks):
                    require(time.perf_counter()-started_wall < 1800, 'Exceeded 30 minute wall clock budget')
                    before = await h.get_snapshot()
                    before_states[:] = [copy.deepcopy(before[str(aid)]) for aid in h.agents if str(aid) in before]
                    day = hm.game_time()['day']
                    if args.mode != 'perf':
                        day_metrics = daily_core.setdefault(day, dict(
                            decaySum=0., decayCount=0, choices=0, forageChoices=0,
                            positiveEdgesStart=await conn.fetchval(edge_sql) if day not in daily_core else None))
                    offset = diagnostics.tell()
                    with contextlib.redirect_stdout(diagnostics), contextlib.redirect_stderr(diagnostics):
                        start = time.perf_counter()
                        await h.tick()
                        elapsed = time.perf_counter()-start
                        if index >= args.warmup:
                            timings.append(elapsed)
                        after = await h.get_snapshot()
                        raw = await redis.get('world:resources')
                        points = json.loads(raw) if raw else []
                        for point in points:
                            if point['stock'] < 0:
                                refill['negativeStock'].append({'tick': index, 'point': point})
                        if args.mode == 'experiment':
                            active.setdefault(day, set()).update(
                                int(aid) for aid in h.agents
                                if after.get(str(aid), {}).get('crafting', None)
                                and after[str(aid)]['crafting']['state'] == 'crafting')
                            observe_queue(after)
                        edges = await conn.fetchval(edge_sql)
                        if day_metrics is not None:
                            day_metrics['positiveEdgesEnd'] = edges
                        sample = {'tick': index, 'clock': hm.game_time(), 'tickSeconds': elapsed, 'animals': after, 'resources': points,
                                  'positiveRelationshipEdges': edges}
                        samples.write(json.dumps(sample, ensure_ascii=False, default=str)+'\n')
                        remaining = h.interval
                        while remaining > 0:
                            step = min(2., remaining)
                            clock[0] += step
                            await conn.execute("SELECT set_config('brief2.epoch',$1,true)", str(clock[0]))
                            await h.advance_paths()
                            remaining -= step
                    diagnostics.flush()
                    require(diagnostics.tell() == offset, f'Tick {index} emitted diagnostics; see diagnostic log')
                    require(not llm_calls, 'LLM call attempted')
                    result['daily'].setdefault(day, {})
                    if index % 20 == 0:
                        print(json.dumps({'mode': args.mode, 'tick': index, 'of': ticks}), flush=True)
            if workshop:
                result['stats'] = [dict(r) for r in await conn.fetch('SELECT * FROM gather_stats_daily ORDER BY game_date,animal_id,item_key')]
                result['craftLog'] = [dict(r) for r in await conn.fetch('SELECT * FROM craft_log ORDER BY finished_at,animal_id')]
                for day in result['daily']:
                    stats = [r for r in result['stats'] if str(r['game_date']) == day]
                    t2 = {}
                    for r in stats:
                        if r['crafted_t2']:
                            t2[r['item_key']] = t2.get(r['item_key'], 0)+r['crafted_t2']
                    participants = sorted({r['animal_id'] for r in stats if r['gathered'] > 0})
                    count = sum(t2.values())
                    third = sum(r['crafted_t3'] for r in stats)
                    completed = {r['animal_id'] for r in stats if r['crafted_t2'] or r['crafted_t3']}
                    processing = completed | active.get(day, set())
                    queued = waiting.get(day, set())
                    production = set(participants) | processing | queued
                    warmup = day == next(iter(result['daily']))
                    common = {'tier2Range': 15 <= count <= 30, 'tier3Minimum': third >= 3,
                              'tier2Diversity': bool(count and max(t2.values())/count < .5)}
                    result['daily'][day] = {
                        'warmup': warmup, 'gatherParticipants': participants,
                        'processingParticipants': sorted(processing), 'queueParticipants': sorted(queued),
                        'productionParticipants': sorted(production),
                        'gatheredUnits': sum(r['gathered'] for r in stats),
                        'tier2ByProduct': t2, 'tier2Total': count, 'tier3Total': third,
                        'gates': None if warmup else {'participation': len(production) >= 25, **common},
                        'legacyGates': {'participation': len(participants) >= 25, **common},
                    }
            for row in daily_core.values():
                row['edgeDelta'] = row['positiveEdgesEnd'] - row['positiveEdgesStart']
                row['forageRate'] = row['forageChoices'] / max(1, row['choices'])
                row['meanDecay'] = row['decaySum'] / max(1, row['decayCount'])
            result['dailyCore'] = daily_core
            metrics.update(positiveEdgesStart=edge_start, positiveEdgesEnd=await conn.fetchval(edge_sql))
            metrics['edgeDelta'] = metrics['positiveEdgesEnd']-edge_start
            metrics['forageRate'] = metrics['forageChoices']/max(1, metrics['choices'])
            metrics['meanDecay'] = metrics['decaySum']/max(1, metrics['decayCount'])
            result.update(ticks=ticks, measuredTicks=len(timings), gameDays=(clock[0]-EPOCH)*12/86400,
                wallSeconds=time.perf_counter()-started_wall, tickMedian=statistics.median(timings),
                tickP95=sorted(timings)[math.ceil(.95*len(timings))-1], llmAttempts=len(llm_calls), executionCompleted=True)
            result['gates'] = {'decayFormula': metrics['decayMismatches'] == 0,
                'resources': bool(refill['nonFullChecks'] and not refill['mismatches'] and not refill['negativeStock']),
                'daily': all(all(d['gates'].values()) for d in result['daily'].values() if d.get('gates') is not None)}
            result['passed'] = args.mode != 'experiment' or all(result['gates'].values())
    finally:
        if conn.is_in_transaction():
            await tx.rollback()
        if owned:
            await redis.flushdb()
        await redis.aclose()
        await conn.close()


def relative(a, b):
    return abs(a-b)/abs(b) if b else (0. if a == 0 else None)


def compare(paths):
    records = [json.loads(Path(p).read_text()) for p in paths]
    require(len(records) == 2, 'Compare exactly two runs: experiment/control or candidate/baseline perf')
    a, b = records
    require(a.get('executionCompleted') and b.get('executionCompleted'), 'Both runs must finish')
    require(a['fixtureHash'] == b['fixtureHash'], 'Fixture hashes differ')
    require(a['ticks'] == b['ticks'], 'Tick counts differ')
    if a['mode'] == b['mode'] == 'perf':
        increase = a['tickMedian']/b['tickMedian']-1
        return {'passed': increase <= .15, 'medianIncrease': increase, 'candidateMedian': a['tickMedian'], 'baselineMedian': b['tickMedian'], 'candidateP95': a['tickP95'], 'baselineP95': b['tickP95'], 'fixtureHash': a['fixtureHash']}
    require(a['mode'] == 'experiment' and b['mode'] == 'control', 'Expected experiment then control')
    require(a['seed'] == b['seed'], 'Seeds differ')
    require(a['dailyCore'].keys() == b['dailyCore'].keys() and len(a['dailyCore']) == 4,
            'Need the same four daily core windows')

    def core_differences(experiment, control):
        differences = {}
        for key in ('meanDecay', 'forageRate', 'edgeDelta'):
            delta = relative(experiment[key], control[key])
            differences[key] = {'experiment': experiment[key], 'control': control[key],
                                'relativeDifference': delta, 'passed': delta is not None and delta <= .05}
        return differences

    daily_core = {day: core_differences(row, b['dailyCore'][day])
                  for day, row in a['dailyCore'].items()}
    return {'passed': a['passed'] and all(
                all(item['passed'] for item in daily_core[day].values())
                for day, row in a['daily'].items() if not row['warmup']),
            'core': core_differences(a['core'], b['core']), 'dailyCore': daily_core,
            'experimentGates': a['gates'], 'daily': a['daily'], 'fixtureHash': a['fixtureHash'],
            'zeroDenominatorRule': 'both zero=0%; nonzero versus zero fails (undefined relative change)'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode', choices=('experiment', 'control', 'perf'), default='experiment')
    p.add_argument('--output', required=True)
    p.add_argument('--fixture')
    p.add_argument('--baseline-harness')
    p.add_argument('--ticks', type=int)
    p.add_argument('--warmup', type=int, default=5)
    p.add_argument('--seed', type=int, default=DEFAULT_SEED)
    p.add_argument('--compare', nargs=2)
    args = p.parse_args()
    result = {'passed': False, 'mode': args.mode, 'seed': args.seed, 'epoch': EPOCH,
              'method': 'Real AnimalHarness.tick and advance_paths every 2 real seconds; indexed rollback-only private schema; real Redis DB14; fixed empty bags; movement excluded from tick timings',
              'limitations': 'Private cloned tables omit foreign keys/triggers. SQL now() in newly parsed application queries and application clock simulated; copied column-default expressions retain pg_catalog.now(), SQL CURRENT_DATE and Redis TTL are real. Aggregate production by gather_stats_daily.game_date, not craft_log.finished_at. No cognition. Control disables workshop tick/consume and uses exact v1.12.0 fallback_plan. Core forage rate counts choose_activity results, decay is observed before gains; edges are affinity>0.'}
    try:
        if args.compare:
            result = compare(args.compare)
        else:
            require(args.fixture, '--fixture required')
            require(args.warmup >= 0, 'Invalid warmup')
            asyncio.run(run(args, result))
    except Exception as exc:
        result['failure'] = {'type': type(exc).__name__, 'message': str(exc), 'traceback': traceback.format_exc()}
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str)+'\n')
    print(json.dumps({'passed': result['passed'], 'output': args.output, 'failure': result.get('failure', {}).get('message')}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
