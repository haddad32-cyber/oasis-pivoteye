"""Rule-based potato growth stage from canopy cover, its trend and flowering."""
from __future__ import annotations

from pivoteye.hub.stages import Stage

__all__ = ["Stage", "growth_stage"]


def growth_stage(days_since_planting: int, canopy_cover_pct: float,
                 canopy_trend: float, flowers_seen: bool) -> Stage:
    """canopy_trend is in cover percentage points per week (positive = rising)."""
    if canopy_cover_pct < 2:
        return Stage.PRE_EMERGENCE
    if canopy_cover_pct < 25:
        return Stage.EMERGENCE
    if days_since_planting > 70 and canopy_trend < -5:
        return Stage.SENESCENCE
    if flowers_seen:
        return Stage.FLOWERING
    if canopy_trend > 0 and canopy_cover_pct < 80:
        return Stage.CANOPY_DEVELOPMENT
    return Stage.TUBER_BULKING
