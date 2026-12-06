"""Epoch-derived game time: progression is independent of tick cadence."""
import time
from datetime import date, timedelta


def game_time(epoch: float | None, *, game_epoch: float, day_zero: date, phase_for_hour) -> dict[str, str]:
    minutes = int(((time.time() if epoch is None else epoch) - game_epoch) * 12 // 60)
    days, minute = divmod(minutes, 1440)
    hour = minute // 60
    return {"day": (day_zero + timedelta(days=days)).isoformat(),
            "hhmm": f"{hour:02d}:{minute % 60:02d}", "phase": phase_for_hour(hour)}


def game_date(clock: dict[str, str] | None, current_time) -> date:
    return date.fromisoformat((clock or current_time())["day"])
