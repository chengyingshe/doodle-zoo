import asyncio
import os
from pathlib import Path
import subprocess
import sys

import httpx
import pytest

from world_harness.cognition import gateway
from world_harness.cognition.planner import Planner


@pytest.mark.parametrize(('mode', 'reason'), [('timeout', 'timeout'), ('status', 'http-failure'), ('parse', 'invalid-response')])
def test_gateway_failure_is_sanitized(mode, reason):
    def serve(request):
        if mode == 'timeout':
            raise httpx.ReadTimeout('sensitive detail', request=request)
        if mode == 'status':
            return httpx.Response(503, text='sensitive detail')
        return httpx.Response(200, json={'choices': [{'message': {'content': 'sensitive detail'}}]})
    calls = []
    def factory(**kw):
        calls.append(kw)
        return httpx.AsyncClient(transport=httpx.MockTransport(serve), **kw)
    llm = gateway.LlmGateway(base_url='https://llm.invalid', api_key='test', model='test',
                             backoff=0, retries=2, client_factory=factory)
    with pytest.raises(gateway.LlmUnavailable, match=f'^{reason}$'):
        asyncio.run(llm.json([]))
    assert len(calls) == 3


@pytest.mark.parametrize('proposal', [[], [{'start': '00:01', 'end': '01:59', 'activity': 'fly', 'label': 'x'}]*12])
def test_planner_rejects_invalid_model_plan(proposal):
    class Model:
        async def json(self, messages):
            return {'plan': proposal}, {}
    reference = [{'start': f'{2*n:02}:00', 'end': f'{2*n+1:02}:59'} for n in range(12)]
    with pytest.raises(gateway.LlmUnavailable, match='invalid-plan'):
        asyncio.run(Planner(Model(), prompt='Test').generate({}, reference=reference, activities={'walk'}))


def test_import_without_optional_adapter():
    from world_harness import __file__ as package_file
    subprocess.run([sys.executable, '-S', '-c', '''
import world_harness
from world_harness.cognition import director, gateway, planner, reflector
from world_harness.cognition.adapters import agentscope
try:
    agentscope.create_agent()
except RuntimeError as exc:
    assert 'world-harness[agentscope]' in str(exc)
else:
    raise AssertionError('adapter must be absent')
'''], check=True, env={**os.environ, 'PYTHONPATH': str(Path(package_file).parents[1])})
