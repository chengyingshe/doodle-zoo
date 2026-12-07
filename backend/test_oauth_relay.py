"""Relay resilience tests: no live provider requests or credentials."""
import asyncio
import logging
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from app.api import auth


@pytest.mark.parametrize('failure', [httpx.ConnectError, httpx.ReadTimeout])
def test_transport_retry(failure, caplog):
    async def run():
        calls = []
        def handle(request):
            calls.append(request)
            if len(calls) == 1:
                raise failure('SECRET must not be logged', request=request)
            return httpx.Response(200, json={'status': 200, 'body': '{"ok":true}'})
        with patch.dict('os.environ', OAUTH_RELAY_URL='https://relay.invalid', OAUTH_RELAY_KEY='SECRET'), patch.object(auth.asyncio, 'sleep', new_callable=AsyncMock) as sleep:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                response = await auth._provider_request(client, 'GET', 'https://api.github.com/user')
            assert response.json() == {'ok': True}
            assert len(calls) == 2
            assert calls[0].extensions['timeout']['read'] == 45
            sleep.assert_awaited_once_with(1)
    with caplog.at_level(logging.WARNING):
        asyncio.run(run())
    assert 'SECRET' not in caplog.text
    assert failure.__name__ in caplog.text


@pytest.mark.parametrize('relay_status,upstream_status', [(502, 200), (200, 401)])
def test_http_status_not_retried(relay_status, upstream_status, caplog):
    async def run():
        calls = []
        def handle(request):
            calls.append(request)
            return httpx.Response(relay_status, json={'status': upstream_status, 'body': 'SECRET'})
        with patch.dict('os.environ', OAUTH_RELAY_URL='https://relay.invalid', OAUTH_RELAY_KEY='SECRET'):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                with pytest.raises(httpx.HTTPStatusError):
                    await auth._provider_request(client, 'GET', 'https://api.github.com/user')
        assert len(calls) == 1
    asyncio.run(run())
    assert f'status={max(relay_status, upstream_status)}' in caplog.text
    assert 'SECRET' not in caplog.text


def test_callback_exhausted_retry(caplog):
    from types import SimpleNamespace
    async def run():
        redis = SimpleNamespace(getdel=AsyncMock(return_value='{"provider":"github","verifier":"SECRET"}'))
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=redis)))
        original_client = httpx.AsyncClient
        calls = []
        def handle(req):
            calls.append(req)
            raise httpx.ConnectError('SECRET', request=req)
        client = original_client(transport=httpx.MockTransport(handle))
        with patch.dict('os.environ', OAUTH_RELAY_URL='https://relay.invalid', OAUTH_RELAY_KEY='SECRET', GITHUB_CLIENT_ID='test', GITHUB_CLIENT_SECRET='SECRET'), patch.object(auth.httpx, 'AsyncClient', return_value=client), patch.object(auth.asyncio, 'sleep', new_callable=AsyncMock):
            with pytest.raises(auth.AuthError) as exc:
                await auth.oauth_callback('github', auth.OAuthCallbackIn(code='SECRET', state='test'), request)
            assert exc.value.status == 400
            assert exc.value.detail == '第三方授权失败，请重试'
            assert len(calls) == 2
    asyncio.run(run())
    assert 'OAuth callback provider=github status=unavailable error=ConnectError' in caplog.text
    assert 'SECRET' not in caplog.text
