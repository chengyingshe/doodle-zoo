from datetime import date

from world_harness import clock as engine


# Stable UTC anchor: 2026-01-01 00:00 UTC is game day 2026-01-01 00:00.
# Epoch-derived (12x), never advanced by ticks, restarts or browser clocks.
GAME_EPOCH = 1767225600
GAME_DAY_ZERO = date(2026, 1, 1)


def phase_for_hour(hour):
    return ("夜晚" if hour < 6 or hour >= 22 else "清晨" if hour < 9 else
             "上午" if hour < 12 else "中午" if hour < 14 else "下午" if hour < 18 else "傍晚")


def game_time(epoch: float | None = None) -> dict[str, str]:
    return engine.game_time(epoch, game_epoch=GAME_EPOCH, day_zero=GAME_DAY_ZERO, phase_for_hour=phase_for_hour)


def game_date(clock: dict[str, str] | None = None) -> date:
    return engine.game_date(clock, game_time)
