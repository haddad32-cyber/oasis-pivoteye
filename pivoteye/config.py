"""Farm configuration loading."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

import yaml

UnitKind = Literal["smart", "cheap", "trap"]
_KINDS = ("smart", "cheap", "trap")


@dataclass(frozen=True)
class UnitConfig:
    unit_id: str
    kind: UnitKind
    radius_m: float


@dataclass(frozen=True)
class FarmConfig:
    center_lat: float
    center_lon: float
    pivot_length_m: float
    cell_m: float
    units: list[UnitConfig]
    hub_url: str
    mm_at_100pct: float
    planting_date: date
    tower_radii_m: list[float] = field(default_factory=list)
    elevation_m: float = 0.0
    disease_model_is_field_trained: bool = False
    trap_interval_h: float = 6.0
    rotation_hours_at_100pct: float = 20.0


def end_tower_id(cfg: FarmConfig) -> str | None:
    """The smart unit on the end tower (largest radius): the only one with GPS."""
    smart = [u for u in cfg.units if u.kind == "smart"]
    return max(smart, key=lambda u: u.radius_m).unit_id if smart else None


def load_config(path: str) -> FarmConfig:
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    units = []
    for u in raw["units"]:
        if u["kind"] not in _KINDS:
            raise ValueError(f"unknown unit kind: {u['kind']!r}")
        units.append(UnitConfig(str(u["unit_id"]), u["kind"], float(u["radius_m"])))
    mm_at_100pct = float(raw["mm_at_100pct"])
    if not mm_at_100pct > 0:
        raise ValueError(f"mm_at_100pct must be > 0, got {mm_at_100pct}")
    planting = raw["planting_date"]
    if not isinstance(planting, date):
        planting = date.fromisoformat(str(planting))
    return FarmConfig(
        center_lat=float(raw["center_lat"]),
        center_lon=float(raw["center_lon"]),
        pivot_length_m=float(raw["pivot_length_m"]),
        cell_m=float(raw["cell_m"]),
        units=units,
        hub_url=str(raw["hub_url"]),
        mm_at_100pct=mm_at_100pct,
        planting_date=planting,
        tower_radii_m=[float(r) for r in raw.get("tower_radii_m", [])],
        elevation_m=float(raw.get("elevation_m", 0.0)),
        disease_model_is_field_trained=bool(
            (raw.get("disease") or {}).get("model_is_field_trained", False)),
        trap_interval_h=float(raw.get("trap_interval_h", 6.0)),
        rotation_hours_at_100pct=float(raw.get("rotation_hours_at_100pct", 20.0)),
    )
