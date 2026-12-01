"""Pivot geometry on a spherical earth (fine at field scale)."""
from __future__ import annotations

import math

EARTH_RADIUS_M = 6_371_000.0


def angle_delta(a_deg: float, b_deg: float) -> float:
    """Signed shortest difference b - a, in (-180, 180]."""
    d = (b_deg - a_deg) % 360.0
    return d - 360.0 if d > 180.0 else d


def bearing_deg(center_lat: float, center_lon: float, lat: float, lon: float) -> float:
    """Initial bearing from center to point, 0-360, north = 0, east = 90."""
    p1, p2 = math.radians(center_lat), math.radians(lat)
    dl = math.radians(lon - center_lon)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360.0


def polar_to_latlon(
    center_lat: float, center_lon: float, angle_deg: float, radius_m: float
) -> tuple[float, float]:
    """Point at the given bearing and distance from center."""
    d = radius_m / EARTH_RADIUS_M
    brg = math.radians(angle_deg)
    p1, l1 = math.radians(center_lat), math.radians(center_lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(brg))
    l2 = l1 + math.atan2(
        math.sin(brg) * math.sin(d) * math.cos(p1),
        math.cos(d) - math.sin(p1) * math.sin(p2),
    )
    return math.degrees(p2), (math.degrees(l2) + 540.0) % 360.0 - 180.0


def sectors_in_ring(ring: int) -> int:
    """Number of sectors in a ring: max(1, round(2*pi*mid_radius/cell_m)).

    The ring's mid radius is (ring + 0.5) * cell_m, so the cell size cancels.
    """
    return max(1, round(2 * math.pi * (ring + 0.5)))


def cell_of(angle_deg: float, radius_m: float, cell_m: float) -> tuple[int, int]:
    """(ring, sector) of the grid cell containing a polar point.

    Rings are cell_m wide; a ring's sector count is sectors_in_ring(ring).
    """
    ring = int(radius_m // cell_m)
    n = sectors_in_ring(ring)
    sector = int((angle_deg % 360.0) / 360.0 * n) % n
    return ring, sector
