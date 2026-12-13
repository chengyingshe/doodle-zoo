"""Line-delimited JSON-RPC MCP transport over stdio (standard library only)."""
import argparse
import asyncio
import importlib
import json
import logging
import sys
from importlib.metadata import PackageNotFoundError, version

from .adapter import HostAdapter
from .tools import WritesDisabled, call_tool, list_tools

PROTOCOLS = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
LOG = logging.getLogger(__name__)


def _error(id, code, message):
    return {'jsonrpc': '2.0', 'id': id, 'error': {'code': code, 'message': message}}


def _reject_constant(value):
    raise ValueError(f'invalid JSON constant: {value}')


class MCPServer:
    def __init__(self, host: HostAdapter, *, allow_writes=False):
        self.host, self.allow_writes = host, allow_writes
        self.initialized = False

    async def handle(self, request):
        if not isinstance(request, dict) or request.get('jsonrpc') != '2.0' or not isinstance(request.get('method'), str):
            return _error(None, -32600, 'Invalid Request')
        if 'id' not in request:
            return None  # Notifications never invoke tools or produce replies.
        id, method, params = request['id'], request['method'], request.get('params', {})
        if type(id) not in (int, str):
            return _error(None, -32600, 'Invalid request id')
        if not isinstance(params, dict):
            return _error(id, -32602, 'Invalid params')
        if method == 'initialize':
            protocol = params.get('protocolVersion')
            if not isinstance(protocol, str):
                return _error(id, -32602, 'protocolVersion is required')
            try:
                release = version('world-harness')
            except PackageNotFoundError:
                release = 'development'
            result = {'protocolVersion': protocol if protocol in PROTOCOLS else PROTOCOLS[0],
                      'capabilities': {'tools': {}},
                      'serverInfo': {'name': 'world-harness', 'version': release}}
            self.initialized = True
        elif method == 'ping':
            result = {}
        elif not self.initialized:
            return _error(id, -32002, 'Initialize first')
        elif method == 'tools/list':
            result = {'tools': list_tools(self.allow_writes)}
        elif method == 'tools/call':
            try:
                value = await call_tool(self.host, self.allow_writes, params.get('name'), params.get('arguments', {}))
                text = json.dumps(value, ensure_ascii=True, allow_nan=False)
                result = {'content': [{'type': 'text', 'text': text}]}
            except (WritesDisabled, ValueError) as exc:
                result = {'isError': True, 'content': [{'type': 'text', 'text': str(exc)}]}
            except Exception:
                LOG.exception('MCP tool failed')
                result = {'isError': True, 'content': [{'type': 'text', 'text': 'Host tool failed'}]}
        else:
            return _error(id, -32601, 'Method not found')
        return {'jsonrpc': '2.0', 'id': id, 'result': result}

    async def serve(self, stdin=None, stdout=None):
        stdin = sys.stdin if stdin is None else stdin
        stdout = sys.stdout if stdout is None else stdout
        while line := await asyncio.to_thread(stdin.readline):
            try:
                request = json.loads(line, parse_constant=_reject_constant)
            except ValueError:
                response = _error(None, -32700, 'Parse error')
            else:
                response = await self.handle(request)
            if response is not None:
                print(json.dumps(response, ensure_ascii=True), file=stdout, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adapter', required=True, metavar='MODULE:FACTORY',
                        help='Trusted local, no-argument HostAdapter factory')
    parser.add_argument('--allow-writes', action='store_true')
    args = parser.parse_args()
    module, sep, factory = args.adapter.partition(':')
    if not (module and sep and factory):
        parser.error('--adapter must be MODULE:FACTORY')

    async def run():
        host = getattr(importlib.import_module(module), factory)()
        await MCPServer(host, allow_writes=args.allow_writes).serve()

    asyncio.run(run())


if __name__ == '__main__':
    main()
