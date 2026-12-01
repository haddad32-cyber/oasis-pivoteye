"""Pivot pass grouping: one full rotation (or a long gap) starts a new pass."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from pivoteye.geo import angle_delta

FULL_TURN_DEG = 360.0
MAX_GAP = timedelta(hours=36)   # R13: night breaks must not split a rotation


@dataclass(frozen=True)
class PassState:
    pass_id: int
    start_angle: float | None
    travelled_deg: float
    last_angle: float | None
    last_ts: datetime


def assign_pass(prev: PassState | None, angle: float | None, ts: datetime) -> PassState:
    """Advance the pass state with one end-tower photo.

    travelled_deg accumulates signed angle deltas, so reversing direction
    reduces it (same pass); |travelled| >= 360 or a gap > 36 h starts a new pass.
    A photo without an angle keeps the pass but refreshes last_ts.
    """
    if prev is None:
        return PassState(1, angle, 0.0, angle, ts)
    if ts - prev.last_ts > MAX_GAP:
        return PassState(prev.pass_id + 1, angle, 0.0, angle, ts)
    if angle is None:
        return replace(prev, last_ts=max(ts, prev.last_ts))
    if prev.last_angle is None:  # pass opened by a photo that had no angle
        return replace(prev, start_angle=angle, last_angle=angle, last_ts=max(ts, prev.last_ts))
    travelled = prev.travelled_deg + angle_delta(prev.last_angle, angle)
    if abs(travelled) >= FULL_TURN_DEG:
        return PassState(prev.pass_id + 1, angle, 0.0, angle, ts)
    return PassState(prev.pass_id, prev.start_angle, travelled, angle, ts)
