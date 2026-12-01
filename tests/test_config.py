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


def _write(tmp_path, text):
    p = tmp_path / "farm.yaml"
    p.write_text(text, encoding="utf-8")
    return str(p)


BASE = """center_lat: 30.4
center_lon: 30.2
pivot_length_m: 450
cell_m: 10
hub_url: http://hub.local:8000
planting_date: 2026-10-15
units:
  - {unit_id: smart-1, kind: smart, radius_m: 100}
  - {unit_id: smart-3, kind: smart, radius_m: 400}
  - {unit_id: trap-1, kind: trap, radius_m: 0}
"""


def test_mm_at_100pct_must_be_positive(tmp_path):
    import pytest
    for bad in ("0", "-2"):
        with pytest.raises(ValueError, match="mm_at_100pct"):
            load_config(_write(tmp_path, BASE + f"mm_at_100pct: {bad}\n"))


def test_new_defaults_and_end_tower(tmp_path):
    from pivoteye.config import end_tower_id
    cfg = load_config(_write(tmp_path, BASE + "mm_at_100pct: 4\n"))
    assert cfg.trap_interval_h == 6.0 and cfg.rotation_hours_at_100pct == 20.0
    assert end_tower_id(cfg) == "smart-3"
    cfg = load_config(_write(tmp_path, BASE + "mm_at_100pct: 4\ntrap_interval_h: 3\n"
                                              "rotation_hours_at_100pct: 18\n"))
    assert cfg.trap_interval_h == 3.0 and cfg.rotation_hours_at_100pct == 18.0
    from pivoteye.hub import app as app_mod
    assert app_mod.end_tower_id is end_tower_id
