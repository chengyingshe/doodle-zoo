"""Validated five-part DomainPack configuration."""
from __future__ import annotations
import json
from pathlib import Path
from dataclasses import dataclass

class DomainPackError(ValueError):
    """A pack is invalid; the message always identifies the offending path."""

@dataclass(frozen=True)
class DomainPackConfig:
    map: dict
    activities: list
    values: dict
    economy: dict
    copy: dict

def _obj(value, path):
    if not isinstance(value, dict):
        raise DomainPackError(f"{path}: expected object")
    return value

def _number(value, path, *, nonnegative=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DomainPackError(f"{path}: expected number")
    if nonnegative and value < 0:
        raise DomainPackError(f"{path}: expected non-negative number")

def load_domain_pack(source: str | Path | dict) -> DomainPackConfig:
    if isinstance(source, (str, Path)):
        try: data = json.loads(Path(source).read_text())
        except (OSError, json.JSONDecodeError) as exc: raise DomainPackError(f"pack: {exc}") from exc
    else: data = source
    data = _obj(data, "pack")
    names = ("map", "activities", "values", "economy", "copy")
    for name in names:
        if name not in data: raise DomainPackError(f"{name}: required")
    map_data = _obj(data["map"], "map")
    for key in ("width", "height"):
        value = map_data.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise DomainPackError(f"map.{key}: expected positive integer")
    _obj(map_data.get("places"), "map.places")
    activities = data["activities"]
    if not isinstance(activities, list) or not activities:
        raise DomainPackError("activities: expected non-empty array")
    for index, activity in enumerate(activities):
        if isinstance(activity, str) and activity.strip(): continue
        if isinstance(activity, dict) and isinstance(activity.get("key"), str) and activity["key"].strip(): continue
        raise DomainPackError(f"activities[{index}]: expected string or object with key")
    values = _obj(data["values"], "values")
    for key in ("decision_minutes", "shop_price"):
        if key in values: _number(values[key], f"values.{key}", nonnegative=True)
    economy = _obj(data["economy"], "economy")
    _obj(economy.get("items"), "economy.items")
    _obj(economy.get("recipes"), "economy.recipes")
    copy = _obj(data["copy"], "copy")
    for key, text in copy.items():
        if not isinstance(key, str) or not isinstance(text, str):
            raise DomainPackError("copy: keys and values must be strings")
    return DomainPackConfig(map_data, activities, values, economy, copy)
