"""Game-independent in-memory agent data shapes."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Persona:
    data: dict = field(default_factory=dict)


@dataclass
class AgentState:
    needs: dict[str, float] = field(default_factory=dict)
    attrs: dict = field(default_factory=dict)
    traits: dict = field(default_factory=dict)
    position: tuple[float, float] | None = None
    path: list = field(default_factory=list)
    plan: list = field(default_factory=list)
    activity: str | None = None
    memory_ref: str | None = None
    relations: dict = field(default_factory=dict)
    inventory: dict | None = None
