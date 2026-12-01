"""Late blight infection risk from the Hutton criteria."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from pivoteye.hub.weather_daily import DailyWeather

_MIN_TEMP_C = 10.0
_MIN_RH90_H = 6.0


@dataclass
class DayWeather:
    day: date
    min_temp_c: float
    hours_rh90: float


def day_weather_from_daily(d: DailyWeather) -> DayWeather | None:
    if d.tmin_c is None or d.hours_rh90 is None:
        return None
    return DayWeather(d.day, d.tmin_c, d.hours_rh90)


def _is_hutton_day(d: DayWeather) -> bool:
    return d.min_temp_c >= _MIN_TEMP_C and d.hours_rh90 >= _MIN_RH90_H


def hutton_periods(days: list[DayWeather]) -> list[date]:
    """Dates on which a Hutton period ended (this and the previous day both qualify)."""
    hutton = {d.day for d in days if _is_hutton_day(d)}
    return sorted(d for d in hutton if d - timedelta(days=1) in hutton)


def blight_risk(days: list[DayWeather]) -> Literal["low", "medium", "high"]:
    if not days:
        return "low"
    last = max(d.day for d in days)
    if any(p >= last - timedelta(days=1) for p in hutton_periods(days)):
        return "high"
    if any(d.day == last and _is_hutton_day(d) for d in days):
        return "medium"
    return "low"
