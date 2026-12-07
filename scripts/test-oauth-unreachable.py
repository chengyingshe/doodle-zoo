"""Run inside deployed backend: real refused transport, isolated ASGI callback.
Only this process overrides relay env; running service configuration is unchanged.
"""
import asyncio
import json
import logging
import os
from urllib.parse import urlparse, parse_qs

import httpx
from fastapi import FastAPI
from redis.asyncio import Redis
from app.api import auth


async def main():
    logging.basicConfig(level=logging.WARNING)
    app = FastAPI()
    app.include_router(auth.router)
    app.add_exception_handler(auth.AuthError, auth.auth_error_handler)
    app.state.redis = Redis.from_url(os.environ['REDIS_URL'], decode_responses=True)
    previous = os.environ.get('OAUTH_RELAY_URL')
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            for provider in ('github', 'google'):
                response = await client.get(f'/api/v1/auth/oauth/{provider}/authorize')
                assert response.status_code == 200
                state = parse_qs(urlparse(response.json()['url']).query)['state'][0]
                print(f'{provider} authorize: 200')
                os.environ['OAUTH_RELAY_URL'] = 'http://127.0.0.1:1'
                response = await client.post(f'/api/v1/auth/oauth/{provider}/callback', json={'state': state, 'code': 'invalid-test-code'})
                assert response.status_code == 400
                assert response.json() == {'error': '第三方授权失败，请重试'}
                print(provider, 'unreachable callback:', response.status_code, json.dumps(response.json(), ensure_ascii=False))
    finally:
        if previous is None: os.environ.pop('OAUTH_RELAY_URL', None)
        else: os.environ['OAUTH_RELAY_URL'] = previous
        await app.state.redis.aclose()
        print('Process environment restored; deployed service environment untouched')


asyncio.run(main())
