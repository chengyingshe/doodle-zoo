"""Offline regressions: python3 -m unittest discover -s backend -p test_account_uxfix.py -v."""
import os
import unittest
from datetime import date, datetime, timedelta, timezone
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI, Depends
from fastapi.testclient import TestClient
from app.api import auth, deps
from app.domain import accounts
from app.api import legacy as legacy_routes
from app.domain import legacy


class TokenTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, JWT_SECRET="offline-test-secret-which-is-at-least-32-bytes")
        self.env.start()
        self.addCleanup(self.env.stop)
        self.user = dict(id=1, role="user", email="account@example.org", nickname="园主", avatar_url=None,
                         password_hash=accounts.hash_password("old-password"), token_version=0,
                         is_active=True, must_change_password=False, created_at="2026-01-01")
        self.pool = SimpleNamespace(fetchrow=AsyncMock(side_effect=lambda *args: dict(self.user)),
                                    fetch=AsyncMock(return_value=[]), execute=AsyncMock(side_effect=self.execute))
        app = FastAPI()
        app.state.pool = self.pool
        app.state.redis = SimpleNamespace(get=AsyncMock(return_value="123456"), delete=AsyncMock())
        app.include_router(auth.router)
        app.add_exception_handler(auth.AuthError, auth.auth_error_handler)
        @app.get('/optional')
        def optional(user=Depends(deps.get_current_user_optional)):
            return {"guest": user is None}
        self.client = TestClient(app)

    async def execute(self, sql, identity, password):
        self.assertIn('token_version=token_version+1', sql)
        self.user.update(password_hash=password, token_version=self.user['token_version'] + 1)
        return 'UPDATE 1'

    def login(self, password):
        return self.client.post('/api/v1/auth/email-login', json={"email": self.user['email'], "password": password})

    def test_change_revokes_access_and_refresh(self):
        tokens = self.login('old-password').json()
        headers = {"Authorization": "Bearer " + tokens['access_token']}
        self.assertEqual(self.client.get('/api/v1/auth/me', headers=headers).status_code, 200)
        response = self.client.post('/api/v1/auth/change-password', headers=headers,
                                    json={"old_password": "old-password", "new_password": "new-password"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get('/api/v1/auth/me', headers=headers).status_code, 401)
        self.assertEqual(self.client.get('/optional', headers=headers).status_code, 401)
        self.assertEqual(self.client.post('/api/v1/auth/refresh', json={"refresh_token": tokens['refresh_token']}).status_code, 401)
        self.assertEqual(self.login('old-password').status_code, 401)
        fresh = self.login('new-password')
        self.assertEqual(fresh.status_code, 200)
        self.assertEqual(accounts.decode_token(fresh.json()['access_token'])['ver'], 1)

    def test_reset_revokes_both_tokens(self):
        tokens = self.login('old-password').json()
        response = self.client.post('/api/v1/auth/reset-password', json={"email": self.user['email'], "code": "123456", "new_password": "reset-password"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get('/api/v1/auth/me', headers={"Authorization": "Bearer " + tokens['access_token']}).status_code, 401)
        self.assertEqual(self.client.post('/api/v1/auth/refresh', json={"refresh_token": tokens['refresh_token']}).status_code, 401)
        self.assertEqual(self.login('reset-password').status_code, 200)


class ProgressTests(unittest.IsolatedAsyncioTestCase):
    def test_merge_max_idempotent_and_no_old_daily_progress(self):
        account = dict(feed_count=3, keeper_points=20, achievements=['first-feed'], tasks_date='today', tasks={'feed': 2}, tasks_claimed=['feed'])
        device = dict(feed_count=5, keeper_points=10, achievements=['first-rate'], tasks_date='today', tasks={'feed': 1, 'soothe': 1}, tasks_claimed=[])
        merged = legacy.merge_progress(account, device, 'today')
        self.assertEqual(merged['feed_count'], 5)
        self.assertEqual(merged['keeper_points'], 20)
        self.assertEqual(merged['tasks'], {'feed': 2, 'soothe': 1})
        self.assertEqual(merged['tasks_claimed'], ['feed'])
        self.assertEqual(legacy.merge_progress(merged, device, 'today'), merged)
        device['tasks_date'] = 'yesterday'
        self.assertNotIn('soothe', legacy.merge_progress(account, device, 'today')['tasks'])

    async def test_account_soothe_and_distinct_pet_task(self):
        row = dict(tasks_date=legacy.task_day(), tasks={}, soothe_count=0, keeper_points=0, achievements=[])
        conn = SimpleNamespace(fetchrow=AsyncMock(return_value=row), execute=AsyncMock())
        with patch.object(legacy, 'refresh_achievements', AsyncMock(return_value=[])):
            result = await legacy.record_visitor_action(conn, {'id': 42}, 'device', 'soothe', 7)
            self.assertEqual(result['tasks']['soothe'], 1)
            sql, *args = conn.execute.call_args.args
            self.assertIn('UPDATE users', sql)
            self.assertEqual(args[0], 42)
            row['tasks'] = {'petAnimals': ['7'], 'pet': 1}
            result = await legacy.record_visitor_action(conn, {'id': 42}, 'device', 'pet', 7)
            self.assertEqual(result['tasks']['pet'], 1)
            row['tasks'] = result['tasks']
            result = await legacy.record_visitor_action(conn, {'id': 42}, 'device', 'pet', 8)
            self.assertEqual(result['tasks']['pet'], 2)

    async def test_achievements_account_not_device(self):
        conn = SimpleNamespace(fetchrow=AsyncMock(return_value={'species': 1, 'level': 1}), execute=AsyncMock())
        row = {'feed_count': 1, 'achievements': []}
        new = await legacy.refresh_achievements(conn, row, {'id': 42}, 'device')
        self.assertEqual(new, ['first-feed'])
        self.assertIn('UPDATE users', conn.execute.call_args.args[0])
        self.assertEqual(conn.execute.call_args.args[1], 42)

    async def test_rate_task_falls_back_when_none_eligible(self):
        conn = SimpleNamespace(fetchval=AsyncMock())
        tasks = {task['id']: dict(task) for task in legacy.TASKS}
        pet = {'id': 'pet', 'label': '抚摸 2 只动物', 'target': 2, 'route': 'map'}
        for ids in (('feed', 'rate', 'soothe'), ('feed', 'plant', 'harvest')):
            rotation = [tasks[task_id] for task_id in ids]
            for eligible in (False, True):
                with self.subTest(rotation=ids, eligible=eligible):
                    conn.fetchval.return_value = eligible
                    expected = [pet if task['id'] == 'rate' and not eligible else dict(task)
                                for task in rotation]
                    with patch.object(legacy, 'daily_tasks', return_value=rotation), \
                            patch.object(legacy, 'task_day', return_value='2040-01-01'):
                        self.assertEqual(await legacy.available_tasks(conn, 'device', {'id': 42}), expected)
                    self.assertEqual(rotation, [tasks[task_id] for task_id in ids])

        # Exercise the real rotation across fixed days, independent of wall time.
        rate_positions = set()
        for offset in range(30):
            day = (date(2040, 1, 1) + timedelta(days=offset)).isoformat()
            rotation = legacy.daily_tasks(day)
            rate_positions.add(next((i for i, task in enumerate(rotation) if task['id'] == 'rate'), None))
            for eligible in (False, True):
                with self.subTest(day=day, eligible=eligible):
                    conn.fetchval.return_value = eligible
                    expected = [pet if task['id'] == 'rate' and not eligible else dict(task)
                                for task in rotation]
                    with patch.object(legacy, 'task_day', return_value=day):
                        self.assertEqual(await legacy.available_tasks(conn, 'device', {'id': 42}), expected)
        self.assertEqual(rate_positions, {None, 0, 1, 2})

    async def test_full_feed_preserves_inventory_and_counters(self):
        @asynccontextmanager
        async def context(value=None):
            yield value
        animal = dict(id=7, satiety=100, owner_user_id=42, custom_foods=[], species='lion', diet='食肉')
        conn = SimpleNamespace(fetchrow=AsyncMock(return_value=animal), execute=AsyncMock(), transaction=lambda: context())
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
            pool=SimpleNamespace(acquire=lambda: context(conn)),
            harness=SimpleNamespace(get_snapshot=AsyncMock(return_value={'7': {'state': {'satiety': 100}}})))) )
        with patch.object(legacy_routes, '_user_state', AsyncMock(return_value={'inventory': {'meat': 2}})):
            result = await legacy_routes.interact_animal(request, {'animalId': 7, 'action': 'feed', 'foodId': 'meat'}, {'id': 42, 'nickname': '园主'})
        self.assertEqual(result['feedEffect'], 'full')
        self.assertEqual(result['inventory'], {'meat': 2})
        self.assertEqual(result['satietyGain'], 0)
        conn.execute.assert_not_awaited()

    async def test_leaderboard_ownership_filter_and_popular_average(self):
        @asynccontextmanager
        async def context():
            yield conn
        async def fetch(sql, *args):
            if "SELECT * FROM animals" in sql:
                return [dict(id=7, rating_count=1, rating_avg=5, image_url=None),
                        dict(id=8, rating_count=10, rating_avg=4, image_url=None)]
            if "board ORDER BY" in sql:
                self.assertIn("a.owner_user_id=u.id AND a.birth_status='born'", sql)
                self.assertIn("a.owner_user_id IS NULL AND a.birth_status='born'", sql)
                self.assertEqual(args, (42, 'device'))
                return [{'identity': 'user:42', 'nickname': '园主', 'points': 8, 'isMe': True}]
            return []
        conn = SimpleNamespace(fetch=AsyncMock(side_effect=fetch))
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
            pool=SimpleNamespace(acquire=context), harness=SimpleNamespace(get_snapshot=AsyncMock(return_value={})))) )
        with patch.object(legacy_routes, 'refresh_thumbnails', AsyncMock()):
            result = await legacy_routes.list_animals(request, 'device', {'id': 42})
        self.assertEqual([animal['id'] for animal in result['popular']], [7, 8])
        self.assertTrue(result['keeperBoard'][0]['isMe'])

    def test_owner_identity_and_rating_key(self):
        row = dict(id=7, device_id='device', owner_user_id=42, guest_created=True, guest_released=False,
                   guest_session_id=None, ratings={'user:42': 4, 'device': 2})
        own = legacy._camel_animal(row, 'different-device', 42)
        self.assertTrue(own['isMine'])
        self.assertEqual(own['myStars'], 4)
        self.assertFalse(legacy._camel_animal(row, 'device', 43)['isMine'])
        self.assertEqual(legacy.visitor_name({'id': 42, 'nickname': '园主甲'}, row), '园主甲')
        self.assertEqual(legacy.visitor_name({'id': 43, 'nickname': '其他人'}, row), '一位游客')


if __name__ == '__main__':
    unittest.main()
