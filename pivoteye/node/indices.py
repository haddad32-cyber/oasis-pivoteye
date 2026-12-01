"""Vegetation index and crop water stress math."""
from __future__ import annotations

import math

import numpy as np


def ndvi(nir: np.ndarray, red: np.ndarray) -> np.ndarray:
    """(nir - red) / (nir + red) as float64; 0 where the denominator is 0."""
    nir = np.asarray(nir, dtype=np.float64)
    red = np.asarray(red, dtype=np.float64)
    num = nir - red
    den = nir + red
    out = np.zeros(np.broadcast(num, den).shape, dtype=np.float64)
    np.divide(num, den, out=out, where=den != 0)
    return out


def plant_mask(ndvi_img: np.ndarray, threshold: float = 0.3) -> np.ndarray:
    """Boolean mask of pixels at or above the NDVI threshold."""
    return np.asarray(ndvi_img) >= threshold


def vpd_kpa(air_c: float, rh_pct: float) -> float:
    """Vapor pressure deficit (kPa) using the Tetens saturation formula."""
    es = 0.6108 * math.exp(17.27 * air_c / (air_c + 237.3))
    return es * (1.0 - rh_pct / 100.0)


def cwsi(
    canopy_c: float,
    air_c: float,
    rh_pct: float,
    a: float = 2.0,
    b: float = -1.9,
    upper: float = 5.0,
) -> float | None:
    """Crop Water Stress Index in [0, 1], or None when the reading is invalid.

    Invalid: canopy more than 8 C below air (wet/sprayed canopy) or RH above
    90% (dew), RH below 0, or any non-finite input (NaN/inf). Default a/b/upper are generic starting values, to be calibrated
    against soil probes in season 1.
    """
    if not all(math.isfinite(x) for x in (canopy_c, air_c, rh_pct)):
        return None
    if canopy_c < air_c - 8 or rh_pct > 90 or rh_pct < 0:
        return None
    lower = a + b * vpd_kpa(air_c, rh_pct)
    denom = upper - lower
    if denom <= 0:
        return None
    value = ((canopy_c - air_c) - lower) / denom
    return min(1.0, max(0.0, value))
