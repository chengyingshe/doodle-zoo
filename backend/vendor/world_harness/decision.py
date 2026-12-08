"""Choose a planned activity with configurable ordered overrides."""
from dataclasses import dataclass


@dataclass(frozen=True)
class NeedOverride:
    need: str
    below: float
    activity: str


class DecisionPolicy:
    def __init__(self, overrides=(), *, fallback=None):
        self.overrides, self.fallback = tuple(overrides), fallback

    def choose(self, agent, plan, world) -> str:
        for rule in self.overrides:
            if float(agent[rule.need]) < rule.below:
                return rule.activity
        if isinstance(plan, str):
            return plan
        for slot in plan:
            if slot['start'] <= world['hhmm'] <= slot['end']:
                return slot['activity']
        if self.fallback is None:
            raise ValueError('no active slot and no fallback configured')
        return self.fallback
