"""MCP tool schemas and explicit read/write permissions."""
from .adapter import HostAdapter
from ..events import validate_event


def _tool(name, description, method, *, write=False, fields=None):
    fields = fields or {}
    return ({'name': name, 'description': description,
             'inputSchema': {'type': 'object', 'properties': fields,
                             'required': list(fields), 'additionalProperties': False}}, method, write)


TOOLS = dict((tool[0]['name'], tool) for tool in (
    _tool('world.state', 'Read the current world snapshot.', 'get_snapshot'),
    _tool('world.agents', 'List agents in the world.', 'list_agents'),
    _tool('world.agent', 'Read the state of one agent.', 'agent_state',
          fields={'id': {'type': 'string'}}),
    _tool('world.trajectory', 'Read the world trajectory.', 'trajectory'),
    _tool('world.perf', 'Read world performance metrics.', 'perf_stats'),
    _tool('world.command', 'Queue a command for the next tick.', 'enqueue_command', write=True,
          fields={'cmd': {'type': 'object', 'required': ['type'],
                          'properties': {'type': {'type': 'string'}, 'tick': {'type': 'integer'}}}}),
    _tool('world.tick', 'Run a bounded number of serialized host ticks.', 'run_ticks', write=True,
          fields={'n': {'type': 'integer', 'minimum': 1, 'maximum': 1000}}),
))


class WritesDisabled(Exception):
    pass


def list_tools(allow_writes):
    return [tool for tool, _, write in TOOLS.values() if not write or allow_writes]


async def call_tool(host: HostAdapter, allow_writes, name, arguments):
    if not isinstance(name, str) or name not in TOOLS:
        raise ValueError('Unknown tool')
    tool, method, write = TOOLS[name]
    if write and not allow_writes:
        raise WritesDisabled('Write tools are disabled; restart with --allow-writes')
    if not isinstance(arguments, dict) or arguments.keys() != tool['inputSchema']['properties'].keys():
        raise ValueError('Tool arguments do not match the schema')
    if name == 'world.agent' and not isinstance(arguments['id'], str):
        raise ValueError('id must be a string')
    if name == 'world.tick' and (type(arguments['n']) is not int or not 1 <= arguments['n'] <= 1000):
        raise ValueError('n must be an integer from 1 to 1000')
    if name == 'world.command':
        validate_event(arguments['cmd'])
    return await getattr(host, method)(**arguments)
