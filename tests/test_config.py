from datetime import date

from pivoteye.config import load_config


def test_config_loads_units():
    cfg = load_config("farm.example.yaml")
    assert {u.kind for u in cfg.units} == {"smart", "cheap", "trap"}


def test_config_fields():
    cfg = load_config("farm.example.yaml")
    assert cfg.pivot_length_m == 450
    assert cfg.cell_m == 10
    assert cfg.hub_url == "http://hub.local:8000"
    assert cfg.mm_at_100pct == 4.0
    assert isinstance(cfg.planting_date, date)
    assert cfg.elevation_m == 30
    assert len(cfg.tower_radii_m) == 8 and cfg.tower_radii_m[0] == 55


def test_config_unit_counts():
    cfg = load_config("farm.example.yaml")
    smart = [u for u in cfg.units if u.kind == "smart"]
    cheap = [u for u in cfg.units if u.kind == "cheap"]
    traps = [u for u in cfg.units if u.kind == "trap"]
    assert [u.radius_m for u in smart] == [100, 250, 400]
    assert cheap[0].radius_m == 12 and cheap[-1].radius_m == 444
    assert len(cheap) == 37
    assert len(traps) == 2 and all(u.radius_m == 0 for u in traps)
