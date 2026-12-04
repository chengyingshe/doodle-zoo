#!/usr/bin/env python3
"""Instrument a separate execution of the frozen brief2 tick runner.

Keep formal timing on the original runner, without profiling. In cProfile,
coroutines suspend at await, so cumulative times are not elapsed async spans;
retain awaited latency separately for DB/Redis and selected production paths.
"""
import cProfile
from collections import defaultdict
from contextlib import contextmanager
from functools import wraps
import importlib
import json
import os
from pathlib import Path
import pstats
import time


@contextmanager
def probe(harness, hm, workshop, conn, redis):
    originals = []
    spans = defaultdict(lambda: [0, 0])
    active = False

    def wrap(obj, name, group, *, asynchronous=False):
        original = getattr(obj, name)
        if asynchronous:
            @wraps(original)
            async def measured(*args, **kwargs):
                if not active:
                    return await original(*args, **kwargs)
                start = time.perf_counter_ns()
                try:
                    return await original(*args, **kwargs)
                finally:
                    row = spans[group]
                    row[0] += 1
                    row[1] += time.perf_counter_ns() - start
        else:
            @wraps(original)
            def measured(*args, **kwargs):
                if not active:
                    return original(*args, **kwargs)
                start = time.perf_counter_ns()
                try:
                    return original(*args, **kwargs)
                finally:
                    row = spans[group]
                    row[0] += 1
                    row[1] += time.perf_counter_ns() - start
        setattr(obj, name, measured)
        originals.append((obj, name, original))

    try:
        # Class methods are used for connections so Pool.acquire() traces the
        # same connection as the direct Pool adapter. Nested SQL helper calls
        # are deliberately not included (execute/fetch* are public boundaries).
        for name in ('execute', 'executemany', 'fetch', 'fetchrow', 'fetchval'):
            wrap(type(conn), name, f'SQL.{name}', asynchronous=True)
        wrap(type(redis), 'execute_command', 'Redis.execute_command', asynchronous=True)
        wrap(harness, 'get_snapshot', 'snapshot.read+decode', asynchronous=True)
        wrap(harness, 'save_snapshot', 'snapshot.write+encode', asynchronous=True)
        wrap(harness, 'choose_activity', 'diagnostic.choose_activity+production', asynchronous=False)
        wrap(harness, '_workshop_diagnostic', 'diagnostic.record_workshop')
        if workshop:
            wrap(workshop, 'resource_state', 'diagnostic.resource_state+production')
            for name in ('tick', 'reconcile', 'mirror'):
                wrap(workshop, name, 'workshop.' + name, asynchronous=True)
            for name in ('station_assignment', 'persistent_target', 'target_recipe', 'primary_deficit'):
                wrap(workshop, name, 'workshop.' + name)
        for module in (importlib.import_module('app.world'), hm, workshop):
            if module:
                wrap(module, 'find_path', f'{module.__name__}.find_path')

        async def tick(path, index):
            nonlocal active
            spans.clear()
            profile = cProfile.Profile()
            started = time.perf_counter_ns()
            active = True
            profile.enable()
            try:
                await harness.tick()
            finally:
                profile.disable()
                active = False
            wall = time.perf_counter_ns() - started
            # pstats: primitive calls, total calls, self seconds, cumulative
            # seconds. Keep all functions, not only top functions per tick.
            stats = pstats.Stats(profile).stats
            with path.open('a') as output:
                output.write(json.dumps({'tick': index, 'wallNs': wall, 'spans': spans,
                    'functions': [[*key, *value[:4]] for key, value in stats.items()]}) + '\n')
            return wall / 1e9
        yield tick
    finally:
        for obj, name, original in reversed(originals):
            setattr(obj, name, original)


def main():
    source_file = Path(os.environ.get('ZOO_TICK_RUNNER', Path(__file__).with_name('simulate_workshop_brief2.py')))
    source = source_file.read_text()
    changes = {
        "require(args.mode != 'perf' or ticks-args.warmup >= 1000, 'Need 1000 measured ticks')":
            "require(args.mode == 'perf' and ticks == 205 and args.warmup == 5, 'Profile exactly 205 ticks')",
        '            result.update(tickSeconds=timings,':
            "            profile_path = Path(args.output).with_suffix('.profile.jsonl')\n"
            "            profile_path.write_text('')\n"
            '            profile_tick = stack.enter_context(probe(h, hm, workshop, conn, redis))\n'
            '            result.update(tickSeconds=timings,',
        '                        start = time.perf_counter()\n                        await h.tick()\n'
        '                        elapsed = time.perf_counter()-start':
            '                        elapsed = await profile_tick(profile_path, index)',
    }
    for old, new in changes.items():
        assert source.count(old) == 1, f'Unexpected frozen runner: {old}'
        source = source.replace(old, new)
    exec(compile(source, str(source_file), 'exec'), {'__name__': '__main__', 'probe': probe})


if __name__ == '__main__':
    main()
