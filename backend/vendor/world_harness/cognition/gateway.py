"""OpenAI-compatible cognition transport; imports HTTP support only on use."""
import asyncio
import json
import os
import re
import time
from typing import Any


class LlmUnavailable(RuntimeError):
    """A fixed, safe classification of an unavailable provider response."""


def json_from_model(text: str) -> dict[str, Any]:
    if not isinstance(text, str):
        raise LlmUnavailable('invalid-response')
    text = text.strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text, flags=re.I)
    try:
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            start, end = text.find('{'), text.rfind('}')
            if start < 0 or end <= start:
                raise
            value = json.loads(text[start:end + 1])
    except (ValueError, RecursionError):
        raise LlmUnavailable('invalid-response') from None
    if not isinstance(value, dict):
        raise LlmUnavailable('invalid-response')
    return value


class LlmGateway:
    def __init__(self, *, base_url=None, api_key=None, model=None, timeout=120,
                 retries=2, backoff=.25, client_factory=None):
        if timeout <= 0 or not 0 <= retries <= 5 or not 0 <= backoff <= 5:
            raise ValueError('invalid transport limits')
        self._settings = tuple((os.getenv(key, '') if value is None else value).strip() for key, value in
                               zip(('LLM_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL'), (base_url, api_key, model)))
        self.timeout, self.retries, self.backoff = timeout, retries, backoff
        self.client_factory = client_factory

    @property
    def configured(self):
        return all(self._settings)

    async def json(self, messages):
        import httpx
        if not self.configured:
            raise LlmUnavailable('unconfigured')
        base, key, model = self._settings
        body = dict(model=model, messages=messages, response_format={'type': 'json_object'})
        started = time.monotonic()
        for attempt in range(self.retries + 1):
            try:
                async with (self.client_factory or httpx.AsyncClient)(timeout=self.timeout) as client:
                    res = await client.post(base.rstrip('/') + '/chat/completions',
                                            headers={'Authorization': 'Bearer ' + key}, json=body)
                    res.raise_for_status()
                    payload = res.json()
                value = json_from_model(payload['choices'][0]['message']['content'])
                usage = payload.get('usage')
                usage = dict(usage) if isinstance(usage, dict) else {}
                usage['elapsed_seconds'] = round(time.monotonic() - started, 3)
                return value, usage
            except httpx.TimeoutException:
                reason = 'timeout'
            except (httpx.HTTPStatusError, httpx.RequestError, httpx.InvalidURL):
                reason = 'http-failure'
            except (ValueError, IndexError, TypeError, KeyError, LlmUnavailable, RecursionError):
                reason = 'invalid-response'
            if attempt < self.retries:
                await asyncio.sleep(self.backoff * 2 ** attempt)
        raise LlmUnavailable(reason)


async def llm_json(messages, timeout=120):
    return await LlmGateway(timeout=timeout).json(messages)
