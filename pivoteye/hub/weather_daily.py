"""Aggregate raw weather-station rows into one local-day summary for ET0."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta, UTC

from pivoteye.hub.db import iso, parse_ts

_MAX_GAP_H = 0.5


@dataclass
class DailyWeather:
    day: date
    tmax_c: float | None
    tmin_c: float | None
    rh_max: float | None
    rh_min: float | None
    u2_ms: float | None
    rs_mj: float | None
    hours_rh90: float | None


def _vals(rows, key):
    return [r[key] for r in rows if r[key] is not None]


def daily_weather(con: sqlite3.Connection, day: date,
                  utc_offset_h: float = 2.0) -> DailyWeather | None:
    """Summary of the local day [00:00, 24:00) at a fixed UTC offset; None if no rows."""
    start = datetime(day.year, day.month, day.day, tzinfo=UTC) - timedelta(hours=utc_offset_h)
    end = start + timedelta(days=1)
    rows = con.execute("SELECT ts,temp_c,rh,wind_ms,solar_wm2 FROM weather"
                       " WHERE ts >= ? AND ts < ? ORDER BY ts", (iso(start), iso(end))).fetchall()
    if not rows:
        return None
    temps, rhs = _vals(rows, "temp_c"), _vals(rows, "rh")
    winds, sols = _vals(rows, "wind_ms"), _vals(rows, "solar_wm2")

    wet_h = 0.0
    for cur, nxt in zip(rows, rows[1:]):
        if cur["rh"] is not None and cur["rh"] >= 90:
            gap_h = (parse_ts(nxt["ts"]) - parse_ts(cur["ts"])).total_seconds() / 3600
            wet_h += min(gap_h, _MAX_GAP_H)

    return DailyWeather(
        day=day,
        tmax_c=max(temps) if temps else None,
        tmin_c=min(temps) if temps else None,
        rh_max=max(rhs) if rhs else None,
        rh_min=min(rhs) if rhs else None,
        u2_ms=sum(winds) / len(winds) if winds else None,
        rs_mj=sum(sols) / len(sols) * 0.0864 if sols else None,
        hours_rh90=wet_h,
    )
