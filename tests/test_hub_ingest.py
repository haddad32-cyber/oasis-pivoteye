import json
import sqlite3
from datetime import date, datetime, timedelta, UTC
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pivoteye.config import FarmConfig, UnitConfig
from pivoteye.hub.app import create_app

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
CFG = FarmConfig(
    center_lat=30.4, center_lon=30.2, pivot_length_m=450, cell_m=10,
    units=[UnitConfig("smart-1", "smart", 100.0), UnitConfig("smart-3", "smart", 400.0),
           UnitConfig("cheap-01", "cheap", 12.0)],
    hub_url="http://hub.local:8000", mm_at_100pct=4.0, planting_date=date(2026, 10, 15),
)


@pytest.fixture
def env(tmp_path):
    db = tmp_path / "hub.db"
    client = TestClient(create_app(CFG, db, tmp_path / "data"))
    return client, db, tmp_path / "data"


def upload(client, unit="smart-3", kind="smart", ts=T0, angle=10.0, capture="c1",
           image="color", radius=400.0, **extra):
    meta = {"unit_id": unit, "kind": kind, "ts": ts.isoformat(), "angle": angle,
            "radius_m": radius, "capture_id": capture, "image": image, **extra}
    ext = ".npy" if image == "thermal" else ".jpg"
    return client.post("/api/upload", files={"file": (f"{capture}-{image}{ext}", b"BYTES")},
                       data={"meta": json.dumps(meta)})


def rows(db, sql, *a):
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    try:
        return con.execute(sql, a).fetchall()
    finally:
        con.close()


def test_upload_stores_photo_and_meta(env):
    client, db, data = env
    r = upload(client, ndvi_mean=0.6, cwsi=0.2, canopy_c=None)
    assert r.status_code == 201
    (row,) = rows(db, "SELECT * FROM photos")
    assert row["id"] == "c1-color"
    assert row["unit_id"] == "smart-3" and row["kind"] == "smart"
    assert row["angle"] == 10.0 and row["radius_m"] == 400.0 and row["pass_id"] == 1
    assert json.loads(row["meta_json"])["ndvi_mean"] == 0.6
    assert Path(row["path"]).read_bytes() == b"BYTES"
    assert "2026-12-01" in str(row["path"])
    assert Path(row["path"]).is_relative_to(data)


def test_thermal_stored_as_npy(env):
    client, db, _ = env
    assert upload(client, image="thermal").status_code == 201
    (row,) = rows(db, "SELECT path FROM photos")
    assert str(row["path"]).endswith(".npy")


def test_reupload_is_idempotent(env):
    client, db, _ = env
    assert upload(client).status_code == 201
    assert upload(client).status_code == 201
    assert len(rows(db, "SELECT * FROM photos")) == 1
    assert len(rows(db, "SELECT * FROM passes")) == 1


def test_ingest_without_angle(env):
    client, db, _ = env
    upload(client, ts=T0, angle=10.0, capture="a")
    r = upload(client, unit="cheap-01", kind="cheap", angle=None, radius=12.0,
               ts=T0 + timedelta(minutes=5), capture="b")
    assert r.status_code == 201
    (row,) = rows(db, "SELECT * FROM photos WHERE id='b-color'")
    assert row["angle"] is None and row["pass_id"] == 1


def test_non_end_tower_does_not_advance_pass(env):
    client, db, _ = env
    upload(client, ts=T0, angle=0.0, capture="a")
    # smart-1 is not the end tower: a wild angle/time must not change passes
    upload(client, unit="smart-1", radius=100.0, angle=200.0,
           ts=T0 + timedelta(hours=10), capture="b")
    (row,) = rows(db, "SELECT pass_id FROM photos WHERE id='b-color'")
    assert row["pass_id"] == 1
    assert len(rows(db, "SELECT * FROM passes")) == 1


def test_first_photo_from_other_unit_creates_pass_one(env):
    client, db, _ = env
    upload(client, unit="cheap-01", kind="cheap", angle=None, radius=12.0, capture="x")
    (row,) = rows(db, "SELECT pass_id FROM photos")
    assert row["pass_id"] == 1
    upload(client, ts=T0 + timedelta(minutes=1), angle=50.0, capture="y")
    (row,) = rows(db, "SELECT pass_id FROM photos WHERE id='y-color'")
    assert row["pass_id"] == 1


def test_angle_endpoint_returns_latest_end_tower_angle(env):
    client, _, _ = env
    assert client.get("/api/angle").json() == {"angle": None, "ts": None}
    upload(client, ts=T0, angle=10.0, capture="a")
    upload(client, ts=T0 + timedelta(minutes=10), angle=20.0, capture="b")
    upload(client, ts=T0 + timedelta(minutes=20), angle=None, capture="c")
    upload(client, unit="smart-1", radius=100.0, ts=T0 + timedelta(minutes=30),
           angle=99.0, capture="d")
    body = client.get("/api/angle").json()
    assert body["angle"] == 20.0
    assert datetime.fromisoformat(body["ts"]) == T0 + timedelta(minutes=10)


def test_new_pass_after_full_turn(env):
    client, db, _ = env
    for i, a in enumerate([0, 90, 180, 270, 359, 5]):
        upload(client, ts=T0 + timedelta(hours=i), angle=float(a), capture=f"c{i}")
    ids = [r["pass_id"] for r in rows(db, "SELECT pass_id FROM photos ORDER BY ts")]
    assert ids == [1, 1, 1, 1, 1, 2]
    # a cheap photo between uses the pass current at its ts
    upload(client, unit="cheap-01", kind="cheap", angle=None, radius=12.0,
           ts=T0 + timedelta(hours=4, minutes=30), capture="z")
    (row,) = rows(db, "SELECT pass_id FROM photos WHERE id='z-color'")
    assert row["pass_id"] == 1


def test_new_pass_after_long_gap(env):
    client, db, _ = env
    upload(client, ts=T0, angle=10.0, capture="a")
    upload(client, ts=T0 + timedelta(hours=14), angle=12.0, capture="b")   # night break
    upload(client, ts=T0 + timedelta(hours=51), angle=14.0, capture="c")   # > 36 h gap
    ids = [r["pass_id"] for r in rows(db, "SELECT pass_id FROM photos ORDER BY ts")]
    assert ids == [1, 1, 2]


def test_reverse_direction_same_pass(env):
    client, db, _ = env
    for i, a in enumerate([0, 90, 180, 90, 0, 270, 180]):
        upload(client, ts=T0 + timedelta(minutes=30 * i), angle=float(a), capture=f"c{i}")
    ids = {r["pass_id"] for r in rows(db, "SELECT pass_id FROM photos")}
    assert ids == {1}


def test_passes_survive_restart(env):
    client, db, data = env
    upload(client, ts=T0, angle=0.0, capture="a")
    upload(client, ts=T0 + timedelta(hours=37), angle=5.0, capture="b")
    client2 = TestClient(create_app(CFG, db, data))
    upload(client2, ts=T0 + timedelta(hours=38), angle=10.0, capture="c")
    (row,) = rows(db, "SELECT pass_id FROM photos WHERE id='c-color'")
    assert row["pass_id"] == 2


def test_upload_bad_meta_rejected(env):
    client, _, _ = env
    r = client.post("/api/upload", files={"file": ("x.jpg", b"B")}, data={"meta": "{nope"})
    assert r.status_code == 422


def test_weather_ecowitt_fields_converted(env):
    client, db, _ = env
    r = client.post("/api/weather", data={
        "dateutc": "2026-12-01 10:00:00", "tempf": "86", "humidity": "40",
        "windspeedmph": "10", "solarradiation": "800", "rainratein": "0.5"})
    assert r.status_code == 200 and r.text == "OK"
    (w,) = rows(db, "SELECT * FROM weather")
    assert w["temp_c"] == pytest.approx(30.0)
    assert w["rh"] == 40
    assert w["wind_ms"] == pytest.approx(4.4704)
    assert w["solar_wm2"] == 800
    assert w["rain_mm"] == pytest.approx(12.7)
    assert w["ts"].startswith("2026-12-01T10:00:00")


def test_weather_missing_fields_are_null(env):
    client, db, _ = env
    r = client.post("/api/weather", data={"dateutc": "now", "tempf": "50"})
    assert r.status_code == 200
    (w,) = rows(db, "SELECT * FROM weather")
    assert w["temp_c"] == pytest.approx(10.0)
    assert w["rh"] is None and w["wind_ms"] is None and w["rain_mm"] is None


def test_soil(env):
    client, db, _ = env
    r = client.post("/api/soil", json={"probe_id": "p1", "vwc_pct": 23.5,
                                       "ts": "2026-12-01T09:00:00+00:00"})
    assert r.status_code == 201
    (s,) = rows(db, "SELECT * FROM soil")
    assert s["probe_id"] == "p1" and s["vwc_pct"] == 23.5
    assert client.post("/api/soil", json={"probe_id": "p2", "vwc_pct": 10}).status_code == 201


def _raw(client, meta_text, name="x.jpg"):
    return client.post("/api/upload", files={"file": (name, b"B")}, data={"meta": meta_text})


def _meta(**kw):
    m = {"unit_id": "smart-3", "kind": "smart", "ts": T0.isoformat(), "angle": 10.0,
         "radius_m": 400.0, "capture_id": "c1", "image": "color"}
    m.update(kw)
    return json.dumps(m)


def test_nan_angle_is_treated_as_null(env):
    client, db, _ = env
    upload(client, ts=T0, angle=10.0, capture="a")
    r = _raw(client, _meta(angle=float("nan"), capture_id="n", ts=(T0 + timedelta(minutes=5)).isoformat()))
    assert r.status_code == 201
    (row,) = rows(db, "SELECT angle FROM photos WHERE id='n-color'")
    assert row["angle"] is None
    r = _raw(client, _meta(angle=float("inf"), capture_id="i", ts=(T0 + timedelta(minutes=6)).isoformat()))
    assert r.status_code == 201
    (p,) = rows(db, "SELECT travelled_deg FROM passes")
    assert p["travelled_deg"] == 0.0


def test_extreme_ts_is_422(env):
    client, _, _ = env
    assert _raw(client, _meta(ts="0001-01-01T00:00:00+14:00")).status_code == 422


def test_bad_image_and_kind_rejected(env):
    client, _, _ = env
    assert _raw(client, _meta(image="gif")).status_code == 422
    assert _raw(client, _meta(kind="drone")).status_code == 422


def test_bad_extension_whitelisted(env):
    client, db, _ = env
    assert _raw(client, _meta(), name="evil.exe").status_code == 201
    (row,) = rows(db, "SELECT path FROM photos")
    assert str(row["path"]).endswith(".jpg")
    assert _raw(client, _meta(capture_id="p"), name="a.png").status_code == 201
    (row,) = rows(db, "SELECT path FROM photos WHERE id='p-color'")
    assert str(row["path"]).endswith(".png")


def test_path_traversal_capture_id_stays_in_data_dir(env):
    client, db, data = env
    assert _raw(client, _meta(capture_id="../x")).status_code == 201
    (row,) = rows(db, "SELECT path FROM photos")
    assert Path(row["path"]).resolve().is_relative_to(data.resolve())


def test_long_photo_id_rejected(env):
    client, _, _ = env
    assert _raw(client, _meta(capture_id="a" * 200)).status_code == 422


def test_end_tower_null_angle_over_http(env):
    client, db, _ = env
    assert upload(client, angle=None, capture="a").status_code == 201
    assert upload(client, angle=30.0, ts=T0 + timedelta(minutes=5), capture="b").status_code == 201
    ids = [r["pass_id"] for r in rows(db, "SELECT pass_id FROM photos ORDER BY ts")]
    assert ids == [1, 1]


@pytest.mark.parametrize("text", ["[]", "5", "null", '"s"'])
def test_non_dict_meta_rejected(env, text):
    client, _, _ = env
    assert _raw(client, text).status_code == 422


# ---- I6: angles for units without GPS, interpolated from the end tower ----------

def _angle(db, pid):
    (row,) = rows(db, "SELECT angle FROM photos WHERE id=?", pid)
    return row["angle"]


def _cheap(client, ts, capture, angle=None):
    return upload(client, unit="cheap-01", kind="cheap", angle=angle, radius=12.0,
                  ts=ts, capture=capture)


def test_ingest_stores_image_and_processed_columns(env):
    client, db, _ = env
    upload(client, image="nir")
    (row,) = rows(db, "SELECT image, processed FROM photos")
    assert row["image"] == "nir" and row["processed"] == 0


def test_cheap_angle_interpolated_between_end_tower_photos(env):
    client, db, _ = env
    upload(client, ts=T0, angle=10.0, capture="e1")
    upload(client, ts=T0 + timedelta(minutes=4), angle=20.0, capture="e2")
    _cheap(client, T0 + timedelta(minutes=1), "a")                  # no node angle
    _cheap(client, T0 + timedelta(minutes=2), "b", angle=99.0)       # stale node angle
    assert _angle(db, "a-color") == pytest.approx(12.5)
    assert _angle(db, "b-color") == pytest.approx(15.0)


def test_interpolation_takes_shortest_arc(env):
    client, db, _ = env
    upload(client, ts=T0, angle=350.0, capture="e1")
    upload(client, ts=T0 + timedelta(minutes=4), angle=10.0, capture="e2")
    _cheap(client, T0 + timedelta(minutes=1), "a")
    assert _angle(db, "a-color") == pytest.approx(355.0)


def test_no_interpolation_when_end_tower_photos_too_far(env):
    client, db, _ = env
    upload(client, ts=T0, angle=10.0, capture="e1")
    upload(client, ts=T0 + timedelta(minutes=30), angle=20.0, capture="e2")
    _cheap(client, T0 + timedelta(minutes=15), "a")
    _cheap(client, T0 + timedelta(minutes=16), "b", angle=33.0)
    assert _angle(db, "a-color") is None
    assert _angle(db, "b-color") == 33.0                              # node's angle kept


def test_late_end_tower_photo_backfills_angle(env):
    client, db, _ = env
    upload(client, ts=T0, angle=10.0, capture="e1")
    _cheap(client, T0 + timedelta(minutes=1), "a")                   # arrives before e2
    _cheap(client, T0 - timedelta(minutes=11), "old")                # outside the window
    assert _angle(db, "a-color") is None
    upload(client, ts=T0 + timedelta(minutes=4), angle=20.0, capture="e2")
    assert _angle(db, "a-color") == pytest.approx(12.5)
    assert _angle(db, "old-color") is None


def test_end_tower_and_trap_angles_untouched(env):
    client, db, _ = env
    upload(client, ts=T0, angle=10.0, capture="e1")
    upload(client, ts=T0 + timedelta(minutes=4), angle=20.0, capture="e2")
    upload(client, unit="trap-1", kind="trap", angle=None, radius=0.0,
           ts=T0 + timedelta(minutes=1), capture="t")
    assert _angle(db, "t-color") is None
    assert _angle(db, "e2-color") == 20.0


def test_weather_upload_also_stores_ecowitt_soil_probes(env):
    client, db, _ = env
    r = client.post("/api/weather", data={
        "dateutc": "2026-12-01 10:00:00", "tempf": "86",
        "soilmoisture1": "21", "soilmoisture3": "17.5", "soilmoisture2": "bad"})
    assert r.status_code == 200
    got = {s["probe_id"]: s["vwc_pct"] for s in rows(db, "SELECT * FROM soil")}
    assert got == {"wh51-1": 21.0, "wh51-3": 17.5}
    assert all(s["ts"].startswith("2026-12-01T10:00:00") for s in rows(db, "SELECT * FROM soil"))
