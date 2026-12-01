from datetime import date, datetime, timedelta, UTC

import pytest

from pivoteye.hub import db
from pivoteye.hub.weather_daily import daily_weather


@pytest.fixture
def con(tmp_path):
    p = tmp_path / "hub.db"
    db.init_db(p)
    c = db.connect(p)
    yield c
    c.close()


def put(con, ts, temp=20.0, rh=50.0, wind=2.0, solar=100.0):
    con.execute("INSERT INTO weather(ts,temp_c,rh,wind_ms,solar_wm2,rain_mm) VALUES(?,?,?,?,?,0)",
                (db.iso(ts), temp, rh, wind, solar))
    con.commit()


def utc(h, m=0, d=10):
    return datetime(2026, 7, d, h, m, tzinfo=UTC)


def test_no_rows_is_none(con):
    assert daily_weather(con, date(2026, 7, 10)) is None


def test_aggregation_and_local_day_boundary(con):
    # local day 10 Jul at UTC+2 = [09 Jul 22:00Z, 10 Jul 22:00Z)
    put(con, utc(21, d=9), temp=50.0)             # before local day: excluded
    put(con, utc(22, d=9), temp=12.0, rh=95, wind=1.0, solar=0.0)    # local 00:00: included
    put(con, utc(10), temp=30.0, rh=40, wind=3.0, solar=400.0)
    put(con, utc(21, 59), temp=20.0, rh=60, wind=2.0, solar=200.0)
    put(con, utc(22), temp=-5.0)                  # next local day: excluded
    w = daily_weather(con, date(2026, 7, 10))
    assert (w.tmax_c, w.tmin_c) == (30.0, 12.0)
    assert (w.rh_max, w.rh_min) == (95, 40)
    assert w.u2_ms == pytest.approx(2.0)
    assert w.rs_mj == pytest.approx(200.0 * 0.0864)


def test_hours_rh90_time_weighted_with_gap_cap(con):
    # local day starts 22:00Z previous day
    put(con, utc(22, 0, d=9), rh=95)   # 1 h gap to next, capped to 0.5 h
    put(con, utc(23, 0, d=9), rh=95)   # 15 min gap -> 0.25 h
    put(con, utc(23, 15, d=9), rh=50)  # not wet
    put(con, utc(23, 30, d=9), rh=90)  # last reading: gap to next none -> counts 0
    w = daily_weather(con, date(2026, 7, 10))
    assert w.hours_rh90 == pytest.approx(0.75)


def test_missing_values_are_none(con):
    con.execute("INSERT INTO weather(ts,temp_c,rh,wind_ms,solar_wm2,rain_mm)"
                " VALUES(?,NULL,NULL,NULL,NULL,0)", (db.iso(utc(10)),))
    con.commit()
    w = daily_weather(con, date(2026, 7, 10))
    assert w.tmax_c is None and w.rs_mj is None and w.u2_ms is None
    assert w.hours_rh90 == 0.0
