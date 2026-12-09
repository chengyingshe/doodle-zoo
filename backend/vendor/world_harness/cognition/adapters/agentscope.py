"""Optional AgentScope bridge; importing world-harness never requires AgentScope."""

def _load():
    try:
        from agentscope.agent import Agent
        from agentscope.credential import OpenAICredential
        from agentscope.formatter import OpenAIMultiAgentFormatter
        from agentscope.model import OpenAIChatModel
        from agentscope.state import AgentState
        return Agent, OpenAICredential, OpenAIMultiAgentFormatter, OpenAIChatModel, AgentState
    except ImportError as exc:
        raise RuntimeError("install world-harness[agentscope] to use this adapter") from exc

def __getattr__(name):
    names = ("Agent", "OpenAICredential", "OpenAIMultiAgentFormatter", "OpenAIChatModel", "AgentState")
    if name in names: return _load()[names.index(name)]
    raise AttributeError(name)

def create_agent(*args, **kwargs):
    Agent, *_ = _load()
    return Agent(*args, **kwargs)
