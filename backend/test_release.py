"""Offline release regression tests; never connect to project services."""
import asyncio
import json
import os
import sys
import types
import unittest
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, Mock, patch

# The host Python 3.10 cannot install production AgentScope 2 (Python 3.11+).
# Only its unused imports are replaced; lifecycle/API/worker code is real.
try:
    import agentscope.agent
except ImportError:
    for module, symbol in (("agent", "Agent"), ("credential", "OpenAICredential"),
                           ("formatter", "OpenAIMultiAgentFormatter"),
                           ("model", "OpenAIChatModel"), ("state", "AgentState")):
        stub = types.ModuleType("agentscope." + module)
        setattr(stub, symbol, type(symbol, (), {}))
        sys.modules[stub.__name__] = stub

from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import lifecycle, birth_pipeline, main
from app.auth import get_current_user_optional


@asynccontextmanager
async def context(value=None):
    yield value


def animal(**changes):
    return dict(id=7, name="测试鸟", image_key="drawings/test.png", image_url="/img/zoo/drawings/test.png",
                frames={"walk1": "/img/zoo/frames/7-walk1.png"}, owner_user_id=None,
                guest_created=True, guest_released=False, device_id="device", guest_session_id="session",
                birth_status="born", **changes)


class ReleaseTests(unittest.IsolatedAsyncioTestCase):
    def setup_app(self, row):
        conn = Mock()
        conn.execute = AsyncMock()
        conn.fetchrow = AsyncMock(return_value=row)
        conn.transaction = lambda: context()
        pool = Mock(acquire=lambda: context(conn))
        app = types.SimpleNamespace(state=types.SimpleNamespace(pool=pool))
        return app, conn

    async def test_owner_policy(self):
        row = animal()
        lifecycle.check_release_owner(row, None, "device", "session")
        for user, device, session in [(None, "other", "session"), (None, "device", "wrong"),
                                      ({"id": 2}, "device", "session")]:
            with self.assertRaises(HTTPException) as error:
                lifecycle.check_release_owner(row, user, device, session)
            self.assertEqual(error.exception.status_code, 403)
        row.update(guest_released=True, guest_session_id=None)
        lifecycle.check_release_owner(row, None, "device", "new-session")
        row.update(owner_user_id=8)
        with self.assertRaises(HTTPException):
            lifecycle.check_release_owner(row, None, "device", "session")
        lifecycle.check_release_owner(row, {"id": 8}, None, None)
        row.update(birth_status="queued")
        with self.assertRaises(HTTPException) as error:
            lifecycle.check_release_owner(row, {"id": 8}, None, None)
        self.assertEqual(error.exception.status_code, 409)

    async def test_shared_cleanup_and_quota(self):
        app, conn = self.setup_app(animal())
        with patch.object(lifecycle, "finish_animal_deletion", AsyncMock()) as finish:
            self.assertTrue(await lifecycle.delete_animal(app, 7, release=True, device_id="device", guest_session_id="session"))
            finish.assert_awaited_once_with(app, 7)
        calls = conn.execute.call_args_list
        sql = "\n".join(c.args[0] for c in calls)
        for table in ("animals", "personas", "relationships", "animal_memories", "animal_reflections",
                      "daily_plans", "agent_states", "attr_snapshots", "birth_jobs", "world_events"):
            self.assertIn("DELETE FROM " + table, sql)
        self.assertIn("guest_created=true", sql)
        self.assertNotIn("guest_created=false", sql)
        self.assertIn("pg_advisory_xact_lock", sql)
        keys, event = calls[-1].args[2:]
        self.assertEqual(len(keys), 5)
        self.assertEqual(event, {"type": "animal_farewell", "animalId": 7, "name": "测试鸟"})

    async def test_not_found_no_cleanup(self):
        app, _ = self.setup_app(None)
        with patch.object(lifecycle, "finish_animal_deletion", AsyncMock()) as finish:
            self.assertFalse(await lifecycle.delete_animal(app, 7))
            finish.assert_not_awaited()

    async def test_cleanup_failure_retains_durable_work(self):
        app, conn = self.setup_app(animal())
        with patch.object(lifecycle, "finish_animal_deletion", AsyncMock(side_effect=OSError)), patch.object(lifecycle.log, "exception"):
            with self.assertRaises(HTTPException) as error:
                await lifecycle.delete_animal(app, 7)
        self.assertEqual(error.exception.status_code, 503)
        self.assertIn("INSERT INTO animal_deletions", conn.execute.call_args.args[0])

    async def test_external_cleanup_then_farewell(self):
        pending = {"object_keys": ["drawings/test.png", "frames/7-walk1.png"],
                   "event": {"type": "animal_farewell", "animalId": 7, "name": "测试鸟"}}
        app, conn = self.setup_app(pending)
        redis = Mock(lock=lambda *a, **kw: context(), eval=AsyncMock(), publish=AsyncMock())
        app.state.redis = redis
        app.state.harness = types.SimpleNamespace(agents={7: object()}, locks={7: object()})
        client = Mock()
        with patch.object(lifecycle, "minio_client", return_value=client), patch.dict(os.environ, MINIO_BUCKET="test-only"):
            await lifecycle.finish_animal_deletion(app, 7)
        self.assertEqual(client.remove_object.call_count, 2)
        self.assertIn("world:deleted", redis.eval.call_args.args[0])
        self.assertEqual(json.loads(redis.publish.call_args.args[1]), pending["event"])
        self.assertNotIn(7, app.state.harness.agents)
        self.assertIn("DELETE FROM animal_deletions", conn.execute.call_args.args[0])

    async def test_worker_deleted_all_steps_noop(self):
        app, conn = self.setup_app(None)
        conn.fetchval = AsyncMock(return_value=None)
        for fn, args in [(birth_pipeline.analysis_step, (Mock(), 7)),
                         (birth_pipeline.frames_step, (Mock(), 7)),
                         (birth_pipeline.relationships_step, (7,))]:
            self.assertFalse(await fn(app.state.pool, *args))
        self.assertEqual(conn.execute.await_count, 6)  # lock and unlock each stage

    async def test_guest_recreation_rejected_before_image_work(self):
        original = getattr(main.app.state, "pool", None)
        main.app.state.pool = types.SimpleNamespace(fetchval=AsyncMock(return_value=1))
        image = types.SimpleNamespace(read=AsyncMock())
        try:
            with self.assertRaises(HTTPException) as error:
                await main.analyze(image=image, name="test", randomName=False, deviceId="device",
                                   artistName="guest", guestSessionId="new", speciesMode="ai",
                                   speciesKey=None, customSpecies=None, user=None)
            self.assertEqual(error.exception.status_code, 403)
            image.read.assert_not_awaited()
            self.assertIn("FROM devices", main.app.state.pool.fetchval.call_args.args[0])
        finally:
            main.app.state.pool = original

    async def test_mark_failure_deleted_noop(self):
        pool = types.SimpleNamespace(fetchrow=AsyncMock(return_value=None))
        with patch.object(birth_pipeline, "worker_context", lambda: context((pool, None, None))):
            self.assertFalse(await birth_pipeline.mark_failure(7, ValueError(), False))

    async def test_worker_lock_released_on_exception(self):
        app, conn = self.setup_app(None)
        conn.fetchval = AsyncMock(return_value=1)
        @birth_pipeline.alive_step
        async def fails(pool, aid):
            raise ValueError("test")
        with self.assertRaises(ValueError):
            await fails(app.state.pool, 7)
        self.assertIn("pg_advisory_unlock", conn.execute.call_args.args[0])


class EndpointTests(unittest.TestCase):
    def test_request_response_and_errors(self):
        main.app.dependency_overrides[get_current_user_optional] = lambda: None
        try:
            client = TestClient(main.app)  # no lifespan: no real services
            with patch.object(main, "delete_animal", AsyncMock(return_value=True)) as delete:
                response = client.post("/api/animals/7/release", json={"deviceId": "device", "guestSessionId": "session"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"released": True, "animalId": 7})
                self.assertEqual(delete.call_args.kwargs["guest_session_id"], "session")
            with patch.object(main, "delete_animal", AsyncMock(return_value=False)):
                self.assertEqual(client.post("/api/animals/7/release", json={}).status_code, 404)
            for code in (403, 409, 503):
                with patch.object(main, "delete_animal", AsyncMock(side_effect=HTTPException(code, "test"))):
                    self.assertEqual(client.post("/api/animals/7/release", json={}).status_code, code)
        finally:
            main.app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()
