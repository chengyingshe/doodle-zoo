"""Pure game-calendar weather rules. No wall clock, network or LLM calls."""
from datetime import date
from world_harness.clock import season_by_month, weighted_pick
from world_harness.rng import RngService

WEATHER_SALT = 1110
_WEATHER_RNG = RngService(lambda domain, day: f'{day.isoformat()}:{WEATHER_SALT}')
WEATHERS = ('sunny', 'cloudy', 'rain', 'snow', 'fog')
WEIGHTS = {
    'spring': (45, 25, 25, 0, 5), 'summer': (55, 20, 20, 0, 5),
    'autumn': (40, 30, 20, 0, 10), 'winter': (35, 25, 5, 30, 5),
}


def season_for_date(day: date) -> str:
    return season_by_month(day, ('winter', 'spring', 'summer', 'autumn'))


def weather_seed(day: date) -> int:
    return _WEATHER_RNG.roll('weather', day)


def weather_for_date(day: date) -> str:
    pick = weather_seed(day) % 100
    return weighted_pick(pick, WEATHERS, WEIGHTS[season_for_date(day)], error='weather weights must sum to 100')


def weather_state(day: date) -> dict:
    return {'gameDate': day.isoformat(), 'weather': weather_for_date(day),
            'season': season_for_date(day), 'weatherSeed': weather_seed(day),
            'activeEvent': None}
