"""Epoch-derived game time: progression is independent of tick cadence."""
import time
from datetime import date, timedelta


def game_time(epoch: float | None, *, game_epoch: float, day_zero: date, phase_for_hour, rate=12) -> dict[str, str]:
    minutes = int(((time.time() if epoch is None else epoch) - game_epoch) * rate // 60)
    days, minute = divmod(minutes, 1440)
    hour = minute // 60
    return {"day": (day_zero + timedelta(days=days)).isoformat(),
            "hhmm": f"{hour:02d}:{minute % 60:02d}", "phase": phase_for_hour(hour)}


def game_date(clock: dict[str, str] | None, current_time) -> date:
    return date.fromisoformat((clock or current_time())["day"])



def season_by_month(day: date, seasons):
    return seasons[(day.month % 12) // 3]


def date_at_timestamp(timestamp, epoch, day_zero, rate):
    return day_zero + timedelta(days=int((timestamp - epoch) * rate // 86400))


def weighted_pick(pick, choices, weights, *, error='weights must sum to 100'):
    for choice, weight in zip(choices, weights):
        if pick < weight:
            return choice
        pick -= weight
    raise AssertionError(error)


class WorldClock:
    def __init__(self, epoch, day_zero, phase_for_hour, *, rate=12):
        self.epoch, self.day_zero, self.phase_for_hour = epoch, day_zero, phase_for_hour
        self.rate = rate

    def time(self, now=None):
        return game_time(now, game_epoch=self.epoch, day_zero=self.day_zero,
                         phase_for_hour=self.phase_for_hour, rate=self.rate)

    def date(self, clock=None):
        return game_date(clock, self.time)

    def window_aligned(self, start_minute, stop_minute, quantum_seconds):
        from fractions import Fraction
        quantum = Fraction(str(quantum_seconds)) * Fraction(str(self.rate))
        if quantum <= 0 or stop_minute <= start_minute:
            raise ValueError('positive quantum and increasing window required')
        return all(Fraction(minute * 60) % quantum == 0 for minute in (start_minute, stop_minute))
