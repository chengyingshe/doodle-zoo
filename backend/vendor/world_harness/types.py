"""Shared transport types; application-specific fields are opaque."""
from typing import Any, TypedDict

class GameTime(TypedDict):
    day: str
    hhmm: str
    phase: str

Tile = tuple[int, int]
Event = dict[str, Any]
Snapshot = dict[str, Any]
