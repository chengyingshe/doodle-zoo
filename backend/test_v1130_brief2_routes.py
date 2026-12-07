"""Brief2 ownership, real-day quotas and DB-before-snapshot regressions."""
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
import sys

import pytest
from fastapi import HTTPException
from app import workshop_routes as routes
from app.domain import workshop
from app.domain import planting


def test_business_day_is_shanghai_not_game_clock():
    assert routes.business_date(datetime(2040, 1, 1, 15, 59, tzinfo=timezone.utc)) == date(2040, 1, 1)
    assert routes.business_date(datetime(2040, 1, 1, 16, 0, tzinfo=timezone.utc)) == date(2040, 1, 2)


def test_payload_and_crop_contract():
    own = {'inventory': {'bag': {'apple': 3}, 'collection': {'golden_acorn': 4}, 'version': 7}}
    before = deepcopy(own)
    result = routes.payload(1, own)
    assert own == before
    assert result['bag'] == {'apple': 3} and result['usedSlots'] == 3
    assert result['capacity'] == 30 and result['collection'] == {'golden_acorn': 4}
    for crop in planting.CROPS.values():
        assert 2 <= crop['yield'] <= 3 and 8 <= crop['satiety'] <= 12
        assert workshop.ITEMS[crop['item_key']]['satiety'] == crop['satiety']
    assert planting.CROPS['berry']['item_key'] != 'berry'


def test_recipient_filters_full_yield_then_distance_then_id(monkeypatch):
    monkeypatch.setattr(planting, 'plot_binding', lambda *a: {'tile': [10, 10]})
    row = {'region': 'meadow', 'plot_index': 0}
    def animal(sector, pos, bag):
        return {'sector': sector, 'pos': pos, 'inventory': {'bag': bag, 'collection': {}, 'version': 0}}
    snapshot = {'1': animal('forest', [10, 10], {}),
                '2': animal('grassland', [10, 10], {'apple': 11}),
                '3': animal('grassland', [11, 10], {'nut': 12, 'wood': 12, 'apple': 4}),
                '10': animal('grassland', [12, 10], {}),
                '4': animal('grassland', [10, 12], {}),
                '5': animal('grassland', [20, 20], {})}
    assert planting.harvest_recipient(snapshot, row, 'apple', 3)[0] == 4
    with pytest.raises(planting.PlantingError):
        planting.harvest_recipient({k: snapshot[k] for k in ('1', '2', '3')}, row, 'apple', 3)


def test_help_quota_full_bag_natural_days_commit_order(monkeypatch):
    day = date(2040, 1, 1)
    game_day = date(2030, 1, 1)
    logs = set()
    committed = []
    tx_depth = 0
    @asynccontextmanager
    async def transaction():
        nonlocal tx_depth
        tx_depth += 1
        saved = set(logs)
        try:
            yield
        except Exception:
            logs.clear(); logs.update(saved)
            raise
        else:
            committed.append(True)
        finally:
            tx_depth -= 1
    async def fetchval(sql, *args):
        if sql.startswith('SELECT count'):
            return sum(a == args[0] and d == args[1] for _, a, d in logs)
        if sql.startswith('SELECT 1'):
            return int(tuple(args) in logs)
        if sql.startswith('INSERT'):
            if tuple(args) in logs:
                return None
            logs.add(tuple(args)); return 1
        raise AssertionError(sql)
    conn = SimpleNamespace(fetchval=fetchval, execute=AsyncMock(), transaction=transaction)
    @asynccontextmanager
    async def acquire():
        yield conn
    lock = asyncio.Lock()
    class Harness:
        snapshot = {'1': {'sector': 'forest', 'inventory': {'bag': {}, 'collection': {}, 'version': 0}}}
        fail = False
        async def get_snapshot(self): return deepcopy(self.snapshot)
        async def save_snapshot(self, snapshot):
            assert tx_depth == 0 and committed and lock.locked()
            if self.fail:
                raise RuntimeError('snapshot unavailable')
            self.snapshot = deepcopy(snapshot)
    h = Harness()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(harness=h,
        pool=SimpleNamespace(acquire=acquire), redis=SimpleNamespace(lock=lambda *a, **k: lock))))
    affinity = AsyncMock(return_value={'awarded': 1})
    monkeypatch.setattr('app.domain.affinity.award_affinity', affinity)
    monkeypatch.setattr(workshop, 'mirror', AsyncMock())
    monkeypatch.setattr(workshop, 'reconcile', AsyncMock())
    monkeypatch.setattr(routes, 'business_date', lambda: day)
    monkeypatch.setattr(routes, 'help_item', AsyncMock(return_value='berry'))
    persist = AsyncMock()
    monkeypatch.setattr(routes.interactions, 'flush', persist)
    monkeypatch.setitem(sys.modules, 'app.world.animal_harness', SimpleNamespace(game_date=lambda: game_day,
        game_time=lambda: {'day': game_day.isoformat(), 'hhmm': '10:00'}))
    async def rejected(device, code):
        before = affinity.await_count
        with pytest.raises(HTTPException) as exc:
            await routes.help_gather(request, 1, {'deviceId': device}, None)
        assert exc.value.status_code == 409 and exc.value.detail['code'] == code
        assert affinity.await_count == before
    async def run():
        nonlocal day, game_day
        result = await routes.help_gather(request, 1, {'deviceId': 'a'}, None)
        assert result['helpGather']['state'] == 'helped_today'
        game_day = date(2030, 1, 2)
        await rejected('a', 'helped_today')
        await routes.help_gather(request, 1, {'deviceId': 'b'}, None)
        await routes.help_gather(request, 1, {'deviceId': 'c'}, None)
        await rejected('d', 'daily_limit')
        day = date(2040, 1, 2)
        await routes.help_gather(request, 1, {'deviceId': 'a'}, None)
        h.snapshot['1']['inventory']['bag'] = {'berry': 12}
        await rejected('full-kind', 'bag_full')
        h.snapshot['1']['inventory']['bag'] = {'wood': 12, 'stone': 12, 'nut': 6}
        await rejected('full-total', 'bag_full')
        h.snapshot['1']['inventory']['bag'] = {}
        h.fail = True
        with pytest.raises(RuntimeError):
            await routes.help_gather(request, 1, {'deviceId': 'crash'}, None)
        assert ('d:crash', 1, day) in logs  # committed DB survives failed publication
        assert persist.await_count == 4
        for recorded in persist.await_args_list:
            [event] = recorded.args[3]
            assert event['event_type'] == 'help_gather' and event['actor_id'] == 1
            assert event['params']['item_key'] == 'berry'
    asyncio.run(run())


def test_help_chooses_highest_stock_even_if_that_kind_is_full(monkeypatch):
    points = [{'id': 'a', 'item': 'wood', 'sector': 'forest', 'stock': 1},
              {'id': 'b', 'item': 'berry', 'sector': 'forest', 'stock': 5},
              {'id': 'c', 'item': 'shell', 'sector': 'pond', 'stock': 5}]
    monkeypatch.setattr(workshop, 'resource_state', lambda *a: points)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=SimpleNamespace(get=AsyncMock(return_value=None)))))
    assert asyncio.run(routes.help_item(request, {'sector': 'forest', 'inventory': {'berry': 12}})) == 'berry'


def test_cas_loser_is_noop_for_animal_and_conflict_for_visitor(monkeypatch):
    row = {'id': 1, 'region': 'meadow', 'plot_index': 0, 'state': 'ready', 'crop': 'apple',
           'remaining': 3, 'version': 8, 'planted_by': 'd:planter'}
    @asynccontextmanager
    async def transaction(): yield
    statements = []
    async def fetchrow(sql, *args):
        statements.append((sql, args))
        return row if sql.startswith('SELECT *') else None
    conn = SimpleNamespace(transaction=transaction, fetchrow=fetchrow)
    monkeypatch.setattr(planting, 'plot_binding', lambda *a: {'tile': [0, 0]})
    snapshot = {'1': {'sector': 'grassland', 'tile': [0, 0], 'inventory': {'bag': {}, 'collection': {}, 'version': 0}}}
    async def run():
        assert await planting.animal_eat(conn, 1, 1) is None
        with pytest.raises(planting.PlantingError):
            await planting.harvest(conn, 1, 'd:visitor', snapshot=snapshot, animal_id=999)
        assert snapshot['1']['inventory']['bag'] == {}
    asyncio.run(run())
    updates = [(sql, args) for sql, args in statements if sql.startswith('UPDATE')]
    assert len(updates) == 2
    assert all('version=$2' in sql and args == (1, 8) for sql, args in updates)
