"""resume2 DomainPack completeness and fail-closed checks."""
import pytest

from app.world import domain_pack


def test_activity_definitions_bind_contracts_and_duration():
    definitions = domain_pack.ZOO_PACK.activities()
    assert definitions
    assert {item.key for item in definitions} == set(domain_pack.ACTIVITY_LABELS)
    assert all(callable(item.preconditions) for item in definitions)
    assert all(callable(item.destination) for item in definitions)
    assert all(callable(item.on_complete) for item in definitions)
    assert all(item.duration is not None for item in definitions)


def test_missing_activity_fails_closed(monkeypatch):
    monkeypatch.setitem(domain_pack.ACTIVITY_LABELS, "__missing_activity__", "缺失")
    monkeypatch.delitem(domain_pack.ACTIVITY_DURATIONS, "__missing_activity__", raising=False)
    with pytest.raises(KeyError):
        domain_pack.ZOO_PACK.activities()


def test_missing_numeric_configuration_fails_closed(monkeypatch):
    monkeypatch.setitem(domain_pack.ROUTING_NUMBERS, "local_route_probability", None)
    with pytest.raises(ValueError, match="numeric configuration"):
        domain_pack.ZOO_PACK.validate()


def test_missing_activity_callback_fails_closed(monkeypatch):
    original = domain_pack.ZOO_PACK.activities
    monkeypatch.setattr(domain_pack.ZOO_PACK, "activities", lambda: [
        domain_pack.ActivityDef(key, duration=1) for key in domain_pack.ACTIVITY_LABELS
    ])
    with pytest.raises(ValueError, match="incomplete activity"):
        domain_pack.ZOO_PACK.validate()
    monkeypatch.setattr(domain_pack.ZOO_PACK, "activities", original)


def test_missing_template_fails_closed(monkeypatch):
    monkeypatch.setattr(domain_pack.ZOO_PACK, "event_templates", lambda: {})
    with pytest.raises(ValueError, match="event template"):
        domain_pack.ZOO_PACK.validate()


def test_route_and_rain_values_are_domain_configuration():
    assert domain_pack.ROUTING_NUMBERS == {
        "local_route_probability": .60,
        "visit_route_probability": .85,
    }
    assert domain_pack.RAIN_FORAGE_RULE == {
        "satiety_threshold": 35,
        "cooldown_seconds": 60,
        "window_seconds": 600,
    }
