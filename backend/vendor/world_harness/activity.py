"""Activity specifications and keyed registration."""
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class ActivityDef:
    key: str
    preconditions: Callable | None = None
    destination: Callable | None = None
    on_complete: Callable | None = None
    interruptible: bool = True
    duration: float | None = None


class ActivityRegistry:
    def __init__(self, activities):
        self._items = {}
        for definition in activities:
            if not definition.key or definition.key in self._items:
                raise ValueError(f'invalid or duplicate activity: {definition.key!r}')
            self._items[definition.key] = definition

    def __getitem__(self, key):
        return self._items[key]
