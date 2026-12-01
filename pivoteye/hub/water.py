"""Crop water need (FAO-56 Penman-Monteith x potato Kc) and pivot speed setting."""
from __future__ import annotations

import math
from dataclasses import dataclass

from pivoteye.hub.i18n import t
from pivoteye.hub.stages import Stage

_GSC = 0.0820            # solar constant, MJ m-2 min-1
_SIGMA = 4.903e-9        # Stefan-Boltzmann, MJ K-4 m-2 day-1

_KC_POTATO = {
    Stage.PRE_EMERGENCE: 0.50,
    Stage.EMERGENCE: 0.50,
    Stage.CANOPY_DEVELOPMENT: 0.825,
    Stage.TUBER_BULKING: 1.15,
    Stage.FLOWERING: 1.15,
    Stage.SENESCENCE: 0.95,
}


def _e0(t_c: float) -> float:
    """Saturation vapour pressure, kPa (FAO-56 eq. 11)."""
    return 0.6108 * math.exp(17.27 * t_c / (t_c + 237.3))


def et0_fao56(tmax_c: float, tmin_c: float, rh_max: float, rh_min: float, u2_ms: float,
              rs_mj: float, elev_m: float, lat_deg: float, doy: int) -> float:
    """Daily reference evapotranspiration, mm/day (FAO-56 Penman-Monteith, G = 0)."""
    tmean = (tmax_c + tmin_c) / 2
    pressure = 101.3 * ((293 - 0.0065 * elev_m) / 293) ** 5.26             # eq. 7
    gamma = 0.000665 * pressure                                            # eq. 8
    es = (_e0(tmax_c) + _e0(tmin_c)) / 2                                   # eq. 12
    ea = (_e0(tmin_c) * rh_max / 100 + _e0(tmax_c) * rh_min / 100) / 2     # eq. 17
    delta = 4098 * _e0(tmean) / (tmean + 237.3) ** 2                       # eq. 13

    phi = math.radians(lat_deg)
    dr = 1 + 0.033 * math.cos(2 * math.pi * doy / 365)                     # eq. 23
    decl = 0.409 * math.sin(2 * math.pi * doy / 365 - 1.39)                # eq. 24
    ws = math.acos(max(-1.0, min(1.0, -math.tan(phi) * math.tan(decl))))   # eq. 25
    ra = (24 * 60 / math.pi) * _GSC * dr * (
        ws * math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.sin(ws))
    rso = (0.75 + 2e-5 * elev_m) * ra                                      # eq. 37
    rns = 0.77 * rs_mj                                                     # eq. 38
    rel = min(rs_mj / rso, 1.0) if rso > 0 else 0.0
    tk4 = ((tmax_c + 273.16) ** 4 + (tmin_c + 273.16) ** 4) / 2
    rnl = _SIGMA * tk4 * (0.34 - 0.14 * math.sqrt(max(ea, 0.0))) * (1.35 * rel - 0.35)  # eq. 39
    rn = rns - rnl

    num = 0.408 * delta * rn + gamma * 900 / (tmean + 273) * u2_ms * (es - ea)
    et0 = num / (delta + gamma * (1 + 0.34 * u2_ms))                       # eq. 6
    return max(et0, 0.0)


def kc_potato(stage: Stage) -> float:
    """FAO-56 potato crop coefficient for a growth stage (development/late use midpoints)."""
    return _KC_POTATO[stage]


@dataclass
class WaterAdvice:
    mm: float
    pivot_percent: int | None
    reason: str
    run_hours: float | None = None   # how long one pass takes at pivot_percent


def pivot_percent(mm: float, mm_at_100pct: float) -> int | None:
    """Pivot speed setting: depth applied is inversely proportional to speed."""
    if mm <= 0:
        return None
    return max(5, min(100, round(100 * mm_at_100pct / mm)))


def irrigation_advice(et0: float, kc: float, soil_vwc_pct: float | None,
                      field_capacity_pct: float = 22.0, refill_pct: float = 16.0,
                      efficiency: float = 0.85,
                      mm_at_100pct: float | None = None,
                      rotation_hours_at_100pct: float | None = None,
                      lang: str = "en") -> WaterAdvice:
    """How much to apply (mm) and, if the 100%-speed depth is known, the pivot setting.

    When even 100% speed applies more than the need, the setting stays 100% and the
    reason says so (R14). run_hours = rotation_hours_at_100pct x 100 / pivot_percent.
    """
    if soil_vwc_pct is not None and soil_vwc_pct >= field_capacity_pct:
        return WaterAdvice(0.0, None, t("water_reason_wet", lang))
    mm = et0 * kc / efficiency
    reason = t("water_reason_crop", lang, mm=f"{et0 * kc:.1f}")
    if soil_vwc_pct is not None and soil_vwc_pct < refill_pct:
        mm *= 1.2
        reason += " " + t("water_reason_refill", lang)
    mm = round(mm, 1)
    pct = pivot_percent(mm, mm_at_100pct) if mm_at_100pct is not None else None
    if pct is not None and mm < mm_at_100pct:
        reason += " — " + t("water_reason_skip", lang, m=f"{mm_at_100pct:g}")
    run_hours = None
    if pct is not None and rotation_hours_at_100pct is not None:
        run_hours = round(rotation_hours_at_100pct * 100 / pct, 1)
    return WaterAdvice(mm, pct, reason, run_hours)
