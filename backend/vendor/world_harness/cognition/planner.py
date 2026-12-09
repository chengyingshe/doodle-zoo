"""Generate and validate optional daily plans outside a simulation tick."""
from collections.abc import Collection, Mapping, Sequence
import json

from .gateway import LlmUnavailable


def plan_windows(reference: Sequence[Mapping]) -> tuple:
    return tuple((slot['start'], slot['end']) for slot in reference)


def validate_plan(plan, *, reference, activities: Collection[str], addresses=None, friends=None):
    """Use the domain's canonical windows and strip unrecognized model fields."""
    if not isinstance(plan, list) or len(plan) != 12 or len(reference) != 12:
        raise ValueError('plan must contain twelve slots')
    cleaned = []
    for slot, (start, end) in zip(plan, plan_windows(reference), strict=True):
        if not isinstance(slot, dict) or (slot.get('start'), slot.get('end')) != (start, end):
            raise ValueError('plan windows do not match')
        activity, label = slot.get('activity'), slot.get('label')
        if not isinstance(activity, str) or activity not in activities:
            raise ValueError('invalid activity')
        if not isinstance(label, str) or not label.strip():
            raise ValueError('invalid label')
        item = dict(start=start, end=end, activity=activity, label=label[:120])
        if 'address' in slot:
            address = slot['address']
            if not isinstance(address, str) or addresses is None or address not in addresses:
                raise ValueError('invalid destination')
            item['address'] = address
        if 'friendId' in slot:
            friend = slot['friendId']
            if type(friend) is not int or friends is None or friend not in friends:
                raise ValueError('invalid friend')
            item['friendId'] = friend
        cleaned.append(item)
    return cleaned


def context_messages(prompt, context, *, max_chars=24000):
    content = json.dumps(context, ensure_ascii=False, default=str)
    if len(content) > max_chars:
        raise LlmUnavailable('context-too-large')
    return [{'role': 'system', 'content': prompt}, {'role': 'user', 'content': content}]


class Planner:
    def __init__(self, gateway, *, prompt):
        self.gateway = gateway
        self.prompt = prompt

    async def generate(self, context, *, reference, activities, addresses=None, friends=None):
        raw, usage = await self.gateway.json(context_messages(self.prompt, {
            **context, 'windows': plan_windows(reference), 'activities': sorted(activities),
        }))
        try:
            plan = validate_plan(raw.get('plan'), reference=reference, activities=activities,
                                 addresses=addresses, friends=friends)
        except ValueError:
            raise LlmUnavailable('invalid-plan') from None
        return plan, usage
