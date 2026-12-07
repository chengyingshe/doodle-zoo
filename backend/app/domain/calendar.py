"""Deterministic calendar generation; no IO, wall clock or model calls."""
from datetime import date, datetime
from world_harness.clock import date_at_timestamp
from world_harness.rng import RngService
from app.world.harness_clock import GAME_DAY_ZERO, GAME_EPOCH
from .species_behavior import species_key, SPECIES_LABELS

LABELS = {'plaza_party':'🎉 广场派对', 'morning_chorus':'🎵 清晨合唱',
          'anniversary':'🎂 入园纪念日', 'wild_visitor':'🌿 野外来客',
          'peacock_show':'🦚 孔雀开屏啦', 'turtle_race':'🐢 乌龟慢跑赛',
          'hummingbird_tour':'🌸 蜂鸟开始采蜜啦'}


_CALENDAR_RNG = RngService(lambda domain, key: f'{key[0]}:{key[1]}:1110')


def roll(day: date, key: str) -> int:
    return _CALENDAR_RNG.roll('calendar', (day, key))


def arrival_game_date(created_at: datetime) -> date:
    return date_at_timestamp(created_at.timestamp(), GAME_EPOCH, GAME_DAY_ZERO, 12)


def events_for_date(day: date, weather: str, animals: list[dict]) -> list[dict]:
    events = []
    def add(kind, start, duration, payload=None):
        events.append({'game_date':day, 'event_type':kind, 'start_game_min':start,
                       'end_game_min':start+duration, 'payload':payload or {}})
    by_species = {}
    for animal in sorted(animals, key=lambda a: a['id']):
        by_species.setdefault(species_key(animal), []).append(animal)
    if day.weekday() == 5:
        add('plaza_party', 1140, 120)
    if roll(day, 'chorus') % 100 < 50:
        add('morning_chorus', 390, 30, {'cancelled':'rain'} if weather == 'rain' else {})
    anniversaries = []
    for animal in animals:
        created = animal.get('created_at')
        if created:
            age = (day-arrival_game_date(created)).days
            if age > 0 and age % 30 == 0:
                anniversaries.append({'animalId':animal['id'], 'name':animal['name'], 'days':age})
    # One calendar row per window, but all simultaneous honorees are retained.
    if anniversaries:
        add('anniversary', 600, 60, {**anniversaries[0], 'honorees':anniversaries})
    absent = sorted(set(SPECIES_LABELS.values())-set(by_species))
    if absent and roll(day, 'visitor') % 100 < 5:
        key = absent[roll(day, 'visitor-species') % len(absent)]
        label = next(label for label, value in SPECIES_LABELS.items() if value == key)
        habitats = ['草原','竹林','水池','雪地','林地','雨林']
        add('wild_visitor', 600+roll(day, 'visitor-time')%301, 60,
            {'species':key, 'speciesLabel':label, 'name':f'野生的{label}',
             'habitat':habitats[roll(day, 'visitor-home')%len(habitats)]})
    species_events = []
    if 'turtle' in by_species and day.weekday() == 6:
        species_events.append(('turtle_race', 660, 60, {'animalId':by_species['turtle'][0]['id']}))
    if 'hummingbird' in by_species and weather == 'sunny' and roll(day, 'tour')%100 < 40:
        species_events.append(('hummingbird_tour', 420, 60, {'animalId':by_species['hummingbird'][0]['id']}))
    if 'peacock' in by_species and weather == 'sunny' and roll(day, 'show')%100 < 30:
        species_events.append(('peacock_show', 600+roll(day, 'show-time')%271, 30, {'animalId':by_species['peacock'][0]['id']}))
    for event in species_events[:2]:
        add(*event)
    return events
