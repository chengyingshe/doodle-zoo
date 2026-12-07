"""Candidate rule gates; deliberately keep the brief's statistical gate strict."""
from collections import Counter
from datetime import date, timedelta

import pytest

from app.domain.weather import WEATHERS, WEIGHTS, season_for_date, weather_for_date, weather_state
from app.domain.species_behavior import SIGNATURE_POOLS, behavior_fields, eligible_actions


@pytest.mark.parametrize('month,season', [(1,'winter'), (3,'spring'), (6,'summer'), (9,'autumn'), (12,'winter')])
def test_season(month, season):
    assert season_for_date(date(2037, month, 1)) == season


def test_weather_determinism():
    assert len({weather_for_date(date(2037, 1, 21)) for _ in range(100)}) == 1


def test_snow_only_in_winter():
    for i in range(3650):
        day = date(2037, 1, 1) + timedelta(days=i)
        assert weather_for_date(day) != 'snow' or season_for_date(day) == 'winter'


def test_world_shape():
    assert set(weather_state(date(2037, 1, 1))) == {'gameDate','weather','weatherSeed','season','activeEvent'}


def test_all_species_have_three_actions():
    assert len(SIGNATURE_POOLS) >= 40
    assert all(len(pool) == 3 for pool in SIGNATURE_POOLS.values())
    ids = [a.id for pool in SIGNATURE_POOLS.values() for a in pool]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize('label', ['猫头鹰','浣熊','刺猬','狐狸'])
def test_nocturnal_custom_labels(label):
    assert behavior_fields({'species':'custom','species_label':label})[0]


def test_unknown_species_safe_default():
    assert behavior_fields({'species':'custom','species_label':'未知物种'}) == (False, None)


def test_cat_diurnal():
    assert not behavior_fields({'species':'cat'})[0]


def test_rain_excludes_sunny_actions():
    for species in SIGNATURE_POOLS:
        assert all(a.context != 'sunny' for a in eligible_actions({'species':species}, {'rain','water'}, {}))


def test_daily_action_cap():
    for species, pool in SIGNATURE_POOLS.items():
        assert eligible_actions({'species':species}, {'any','sunny','water','friend','night','rain','fed'}, {a.id:2 for a in pool}) == []


def test_3650_day_season_distribution_strict_brief_gate():
    failures = []
    for season, weights in WEIGHTS.items():
        days = [date(2037,1,1) + timedelta(days=i) for i in range(3650)
                if season_for_date(date(2037,1,1) + timedelta(days=i)) == season]
        counts = Counter(map(weather_for_date, days))
        for weather, weight in zip(WEATHERS, weights):
            deviation = counts[weather] / len(days) * 100 - weight
            if abs(deviation) >= 3:
                failures.append(f'{season}/{weather}: {deviation:+.2f} percentage points')
    assert not failures, '; '.join(failures)
