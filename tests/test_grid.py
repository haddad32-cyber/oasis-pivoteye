import json

from pivoteye.geo import cell_of, sectors_in_ring
from pivoteye.hub import db
from pivoteye.hub.grid import aggregate_pass


def add(con, pid, cap, kind, angle, radius, meta, pass_id=1):
    meta = {"capture_id": cap, **meta}
    con.execute(
        "INSERT INTO photos(id,unit_id,kind,ts,angle,radius_m,pass_id,path,meta_json)"
        " VALUES(?,?,?,?,?,?,?,?,?)",
        (pid, "u1", kind, "2026-01-01T00:00:00", angle, radius, pass_id, "p", json.dumps(meta)))


def rows(con, pass_id=1):
    return {(r["ring"], r["sector"], r["metric"]): r["value"] for r in con.execute(
        "SELECT * FROM cells WHERE pass_id=?", (pass_id,))}


def make(tmp_path):
    p = tmp_path / "hub.db"
    db.init_db(p)
    return db.connect(p)


def test_sectors_in_ring_matches_cell_of():
    assert sectors_in_ring(0) == 3
    assert sectors_in_ring(25) == 160
    ring, sector = cell_of(359.9, 255, 10)
    assert ring == 25 and sector == 159


def test_dedupes_by_capture_and_averages(tmp_path):
    con = make(tmp_path)
    # one capture = 3 photo rows, counted once
    for i, k in enumerate(("color", "nir", "thermal")):
        add(con, f"a{i}", "capA", k, 10, 55, {"cwsi": 0.4, "ndvi_mean": 0.6})
    add(con, "b0", "capB", "color", 10.1, 55.5, {"cwsi": 0.2, "ndvi_mean": None})
    aggregate_pass(con, 1, 10)
    ring, sector = cell_of(10, 55, 10)
    r = rows(con)
    assert abs(r[(ring, sector, "cwsi")] - 0.3) < 1e-9
    assert abs(r[(ring, sector, "ndvi")] - 0.6) < 1e-9
    assert (ring, sector, "disease_score") not in r


def test_skips_null_angle_or_radius(tmp_path):
    con = make(tmp_path)
    add(con, "a", "capA", "color", None, 55, {"cwsi": 0.9})
    add(con, "b", "capB", "color", 10, None, {"cwsi": 0.9})
    aggregate_pass(con, 1, 10)
    assert rows(con) == {}


def test_other_pass_ignored_and_rerun_idempotent(tmp_path):
    con = make(tmp_path)
    add(con, "a", "capA", "color", 10, 55, {"cwsi": 0.4, "disease_score": 0.1})
    add(con, "b", "capB", "color", 10, 55, {"cwsi": 0.9}, pass_id=2)
    aggregate_pass(con, 1, 10)
    first = rows(con)
    aggregate_pass(con, 1, 10)
    assert rows(con) == first
    assert con.execute("SELECT COUNT(*) FROM cells").fetchone()[0] == len(first) == 2
    assert rows(con, 2) == {}
    # new data arrives, re-run replaces rather than appends
    add(con, "c", "capC", "color", 10, 55, {"cwsi": 0.8})
    aggregate_pass(con, 1, 10)
    ring, sector = cell_of(10, 55, 10)
    assert abs(rows(con)[(ring, sector, "cwsi")] - 0.6) < 1e-9


def test_non_finite_values_skipped(tmp_path):
    con = make(tmp_path)
    add(con, "a", "capA", "color", 10, 55, {"cwsi": float("nan"), "ndvi_mean": 0.6})
    add(con, "b", "capB", "color", 10.1, 55.5, {"cwsi": 0.2, "ndvi_mean": float("inf")})
    aggregate_pass(con, 1, 10)
    got = rows(con)
    ring, sector = cell_of(10, 55, 10)
    assert got[(ring, sector, "cwsi")] == 0.2
    assert got[(ring, sector, "ndvi")] == 0.6
