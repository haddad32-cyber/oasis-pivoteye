"""Potato growth stages (shared by water advice and the stage estimator)."""
from __future__ import annotations

from enum import Enum


class Stage(Enum):
    PRE_EMERGENCE = "pre_emergence"
    EMERGENCE = "emergence"
    CANOPY_DEVELOPMENT = "canopy_development"
    TUBER_BULKING = "tuber_bulking"
    FLOWERING = "flowering"
    SENESCENCE = "senescence"
