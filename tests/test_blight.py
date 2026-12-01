from datetime import date, timedelta

from pivoteye.hub.blight import DayWeather, blight_risk, day_weather_from_daily, hutton_periods
from pivoteye.hub.weather_daily import DailyWeather

D0 = date(2026, 7, 1)


def w(offset, tmin=12.0, h=8.0):
    return DayWeather(D0 + timedelta(days=offset), tmin, h)


def test_hutton_two_days_triggers():
    assert hutton_periods([w(0), w(1)]) == [D0 + timedelta(days=1)]


def test_hutton_one_cold_day_breaks_it():
    assert hutton_periods([w(0), w(1, tmin=8.0), w(2)]) == []


def test_hutton_missing_day_breaks_chain():
    assert hutton_periods([w(0), w(2)]) == []


def test_hutton_unsorted_input():
    assert hutton_periods([w(1), w(0)]) == [D0 + timedelta(days=1)]


def test_blight_risk_levels():
    assert blight_risk([w(0), w(1)]) == "high"
    assert blight_risk([w(0), w(1), w(2, tmin=5.0)]) == "high"  # period ended 1 day ago
    assert blight_risk([w(0, tmin=5.0), w(1)]) == "medium"
    assert blight_risk([w(0), w(1), w(2, tmin=5.0), w(3, tmin=5.0)]) == "low"


def test_blight_risk_empty():
    assert blight_risk([]) == "low"


def test_day_weather_from_daily():
    d = DailyWeather(D0, 20.0, 11.0, 95.0, 60.0, 2.0, 15.0, 7.0)
    assert day_weather_from_daily(d) == DayWeather(D0, 11.0, 7.0)
    assert day_weather_from_daily(DailyWeather(D0, 20.0, None, 95.0, 60.0, 2.0, 15.0, 7.0)) is None
    assert day_weather_from_daily(DailyWeather(D0, 20.0, 11.0, 95.0, 60.0, 2.0, 15.0, None)) is None
