"""Decide when a camera unit should take a photo."""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from astral import LocationInfo
from astral.sun import sun

from pivoteye.geo import angle_delta


def should_capture(
    last_angle: float | None,
    angle: float | None,
    radius_m: float,
    step_m: float = 8.0,
) -> bool:
    """True once the arc travelled since the last photo reaches step_m.

    Always True when there is no previous photo. If angle is None (no GPS)
    this returns False; the caller applies its time-based fallback.
    """
    if last_angle is None:
        return True
    if angle is None:
        return False
    arc_m = abs(angle_delta(last_angle, angle)) * math.pi / 180.0 * radius_m
    return arc_m >= step_m


def is_daylight(ts: datetime, lat: float, lon: float, margin_min: int = 30) -> bool:
    """True between sunrise + margin and sunset - margin (ts must be tz-aware)."""
    s = sun(LocationInfo(latitude=lat, longitude=lon).observer, date=ts.date(), tzinfo=ts.tzinfo)
    margin = timedelta(minutes=margin_min)
    return s["sunrise"] + margin <= ts <= s["sunset"] - margin
