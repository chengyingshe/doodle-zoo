"""Pure game-calendar weather rules. No wall clock, network or LLM calls."""
from datetime import date
from hashlib import sha256

WEATHER_SALT = 1110
WEATHERS = ('sunny', 'cloudy', 'rain', 'snow', 'fog')
WEIGHTS = {
    'spring': (45, 25, 25, 0, 5), 'summer': (55, 20, 20, 0, 5),
    'autumn': (40, 30, 20, 0, 10), 'winter': (35, 25, 5, 30, 5),
}


def season_for_date(day: date) -> str:
    return ('winter', 'spring', 'summer', 'autumn')[(day.month % 12) // 3]


def weather_seed(day: date) -> int:
    return int(sha256(f'{day.isoformat()}:{WEATHER_SALT}'.encode()).hexdigest()[:8], 16)


def weather_for_date(day: date) -> str:
    pick = weather_seed(day) % 100
    for weather, weight in zip(WEATHERS, WEIGHTS[season_for_date(day)]):
        if pick < weight:
            return weather
        pick -= weight
    raise AssertionError('weather weights must sum to 100')


def weather_state(day: date) -> dict:
    return {'gameDate': day.isoformat(), 'weather': weather_for_date(day),
            'season': season_for_date(day), 'weatherSeed': weather_seed(day),
            'activeEvent': None}
