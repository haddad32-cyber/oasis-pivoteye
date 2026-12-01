import importlib.util
import json
import threading
from datetime import date, datetime, timedelta, UTC
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pivoteye.config import FarmConfig, UnitConfig, load_config
from pivoteye.geo import sectors_in_ring
from pivoteye.hub import db as hubdb
from pivoteye.hub import i18n
from pivoteye.hub.app import create_app
from pivoteye.hub.grid import aggregate_pass

ROOT = Path(__file__).resolve().parent.parent
SUSPECTED_AR = "مشتبه به — يرجى الفحص"
SUSPECTED_EN = "suspected — please check"

CFG = FarmConfig(
    center_lat=30.4, center_lon=30.2, pivot_length_m=100, cell_m=10,
    units=[UnitConfig("smart-1", "smart", 50.0), UnitConfig("trap-1", "trap", 0.0)],
    hub_url="http://hub.local:8000", mm_at_100pct=4.0, planting_date=date(2026, 10, 15),
    tower_radii_m=[25.0, 50.0, 75.0, 100.0], elevation_m=30.0,
)


def _fake_season():
    spec = importlib.util.spec_from_file_location("fake_season", ROOT / "scripts" / "fake_season.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def env(tmp_path):
    """Small field (100 m radius), uniform vigour, one blight patch near tower 3."""
    db, data = tmp_path / "hub.db", tmp_path / "data"
    client = TestClient(create_app(CFG, db, data))
    (data / "photos").mkdir(parents=True)
    placeholder = data / "photos" / "placeholder.jpg"
    placeholder.write_bytes(b"\xff\xd8JPEGBYTES")
    con = hubdb.connect(db)
    now = datetime.now(UTC)
    con.execute("INSERT INTO passes VALUES(1,?,0,360,359,?)", (hubdb.iso(now), hubdb.iso(now)))
    n = 0
    for ring in range(10):
        count = sectors_in_ring(ring)
        for sector in range(count):
            angle = (sector + 0.5) / count * 360
            blight = ring == 8 and abs(angle - 90) < 25   # radius 85 m: tower 3 (75 m) + 10 m
            meta = {"unit_id": "smart-1", "kind": "smart", "capture_id": f"p-{n}",
                    "image": "color", "cwsi": 0.3, "ndvi_mean": 0.7, "pest_score": 0.0,
                    "disease_score": 0.9 if blight else 0.05, "canopy_cover_pct": 60.0}
            if blight:
                meta["detections"] = [{"label": "late_blight", "score": 0.9, "box": [0, 0, 5, 5],
                                       "suspected": True, "crop": None}]
            con.execute(
                "INSERT INTO photos(id,unit_id,kind,ts,angle,radius_m,pass_id,path,meta_json)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (f"p-{n}", "smart-1", "smart", hubdb.iso(now), angle, (ring + 0.5) * 10, 1,
                 str(placeholder), json.dumps(meta)))
            n += 1
    con.commit()
    aggregate_pass(con, 1, CFG.cell_m)
    con.close()
    return client, db, data


def test_layer_geojson_has_cells(env):
    client, _, _ = env
    gj = client.get("/api/layers/disease_score").json()
    assert gj["type"] == "FeatureCollection"
    feats = gj["features"]
    assert len(feats) > 100
    f = feats[0]
    assert f["geometry"]["type"] == "Polygon"
    ring0 = f["geometry"]["coordinates"][0]
    assert ring0[0] == ring0[-1]
    for k in ("ring", "sector", "value", "a0", "a1", "r0", "r1"):
        assert k in f["properties"]
    assert any(x["properties"]["value"] > 0.5 for x in feats)
    assert client.get("/api/layers/nonsense").status_code == 404


def test_hotspots_include_directions(env):
    client, _, _ = env
    spots = client.get("/api/hotspots?lang=en").json()["hotspots"]
    blight = [s for s in spots if s["metric"] == "disease_score"]
    assert blight
    text = blight[0]["directions"]
    assert "Tower 3" in text and "about 10 m toward the end" in text
    assert blight[0]["photos"] and blight[0]["photos"][0].startswith("/photos/")
    ar = client.get("/api/hotspots?lang=ar").json()["hotspots"]
    assert "البرج 3" in [s for s in ar if s["metric"] == "disease_score"][0]["directions"]


def test_arabic_page_is_rtl(env):
    client, _, _ = env
    html = client.get("/").text            # default language is Arabic
    assert '<html lang="ar" dir="rtl">' in html
    assert '<html lang="en" dir="ltr">' in client.get("/?lang=en").text


def test_suspected_label_shown(env):
    client, _, _ = env
    ar = client.get("/api/hotspots?lang=ar").json()["hotspots"]
    b = [s for s in ar if s["metric"] == "disease_score"][0]
    assert b["suspected"] is True and b["suspected_label"] == SUSPECTED_AR
    en = client.get("/api/hotspots?lang=en").json()["hotspots"]
    assert [s for s in en if s["metric"] == "disease_score"][0]["suspected_label"] == SUSPECTED_EN
    assert i18n.t("suspected", "ar") == SUSPECTED_AR
    assert i18n.t("suspected", "en") == SUSPECTED_EN


def test_water_unavailable_when_weather_fields_missing(env):
    client, db, _ = env
    r = client.get("/api/water/today")          # no weather rows at all
    assert r.status_code == 200 and r.json()["available"] is False
    con = hubdb.connect(db)
    y = datetime.now(UTC) - timedelta(days=1)
    con.execute("INSERT INTO weather(ts,temp_c) VALUES(?,?)", (hubdb.iso(y), 20.0))
    con.commit()
    con.close()
    r = client.get("/api/water/today?lang=ar")  # rows exist but RH, wind, solar are None
    assert r.status_code == 200
    assert r.json()["available"] is False and r.json()["reason"]


def test_water_advice_with_full_weather(env):
    client, db, _ = env
    con = hubdb.connect(db)
    start = datetime.now(UTC) - timedelta(days=3)
    for h in range(72):
        con.execute("INSERT INTO weather VALUES(?,?,?,?,?,?)",
                    (hubdb.iso(start + timedelta(hours=h)), 15 + (h % 24) / 2, 40 + (h % 24),
                     2.0, 600.0, 0.0))
    con.execute("INSERT INTO soil VALUES(?,?,?)", (hubdb.iso(datetime.now(UTC)), "p1", 14.0))
    con.commit()
    con.close()
    j = client.get("/api/water/today").json()
    assert j["available"] is True
    assert j["mm"] > 0 and j["pivot_percent"] and j["stage"]


def test_photo_endpoint_serves_and_rejects(env):
    client, _, _ = env
    ok = client.get("/photos/p-3")
    assert ok.status_code == 200 and ok.content.startswith(b"\xff\xd8")
    assert client.get("/photos/nope").status_code == 404
    assert client.get("/photos/..%2F..%2Fhub.db").status_code == 404
    assert client.get("/photos/../../etc/passwd").status_code == 404


def test_photo_outside_data_dir_rejected(env, tmp_path):
    client, db, _ = env
    secret = tmp_path / "secret.jpg"
    secret.write_bytes(b"x")
    con = hubdb.connect(db)
    con.execute("UPDATE photos SET path=? WHERE id='p-1'", (str(secret),))
    con.commit()
    con.close()
    assert client.get("/photos/p-1").status_code == 404


def test_no_external_urls_in_page_assets(env):
    client, _, _ = env
    for url in ("/?lang=en", "/static/app.js"):
        body = client.get(url).text
        assert "http://" not in body and "https://" not in body, url


def test_passes_blight_traps_endpoints(env):
    client, db, _ = env
    assert client.get("/api/passes").json()[0]["pass_id"] == 1
    assert client.get("/api/blight").json()["risk"] in ("unknown", "low", "medium", "high")
    con = hubdb.connect(db)
    con.execute("INSERT INTO trap_counts VALUES(?,?,?)",
                (hubdb.iso(datetime.now(UTC)), "trap-1", 7))
    con.commit()
    con.close()
    t = client.get("/api/traps").json()
    assert len(t["days"]) == 14 and sum(t["units"]["trap-1"]) == 7


def _worker_threads():
    return [t for t in threading.enumerate() if t.name == "pivoteye-worker"]


def test_worker_disabled_by_default(tmp_path):
    with TestClient(create_app(CFG, tmp_path / "h.db", tmp_path / "d")) as c:
        c.get("/api/passes")
        assert _worker_threads() == []


def test_worker_survives_exceptions_and_stops(tmp_path, monkeypatch):
    import time
    from pivoteye.hub import app as app_mod, worker
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise RuntimeError("boom")

    monkeypatch.setattr(worker, "process_new", boom)
    monkeypatch.setattr(app_mod, "WORKER_INTERVAL_S", 0.02)
    with TestClient(create_app(CFG, tmp_path / "h.db", tmp_path / "d", start_worker=True)):
        deadline = time.time() + 3
        while len(calls) < 3 and time.time() < deadline:
            time.sleep(0.02)
        assert len(calls) >= 3 and len(_worker_threads()) == 1   # kept looping after errors
    assert _worker_threads() == []


def test_fake_season_shows_ring_and_patch(tmp_path):
    fs = _fake_season()
    cfg = load_config(str(ROOT / "farm.example.yaml"))
    db, data = tmp_path / "f.db", tmp_path / "data"
    fs.build_season(cfg, db, data)
    client = TestClient(create_app(cfg, db, data))
    spots = client.get("/api/hotspots?lang=en").json()["hotspots"]
    assert any(s["kind"] == "ring" and s["metric"] == "cwsi" for s in spots)
    assert any(s["metric"] == "disease_score" and s["kind"] == "patch" for s in spots)
    assert client.get("/api/water/today").json()["available"] is True
    # sparse like the real system: CWSI/NDVI only on the 3 smart-unit rings
    con = hubdb.connect(db)
    cw_rings = {r[0] for r in con.execute("SELECT DISTINCT ring FROM cells WHERE metric='cwsi'")}
    nd_rings = {r[0] for r in con.execute("SELECT DISTINCT ring FROM cells WHERE metric='ndvi'")}
    con.close()
    assert cw_rings == nd_rings == {10, 25, 40}


def _add_weather(db):
    con = hubdb.connect(db)
    start = datetime.now(UTC) - timedelta(days=3)
    for h in range(72):
        con.execute("INSERT INTO weather VALUES(?,?,?,?,?,?)",
                    (hubdb.iso(start + timedelta(hours=h)), 15 + (h % 24) / 2, 40 + (h % 24),
                     2.0, 600.0, 0.0))
    con.commit()
    con.close()


def test_water_need_layer_on_fake_season(tmp_path):
    fs = _fake_season()
    cfg = load_config(str(ROOT / "farm.example.yaml"))
    db, data = tmp_path / "f.db", tmp_path / "data"
    fs.build_season(cfg, db, data)
    client = TestClient(create_app(cfg, db, data))
    mm = client.get("/api/water/today").json()["mm"]
    gj = client.get("/api/layers/water_need?lang=en").json()
    assert gj["message"] is None and len(gj["features"]) > 1000
    vals = {(f["properties"]["ring"], f["properties"]["sector"]): f["properties"]["value"]
            for f in gj["features"]}
    dry = [v for (r, _), v in vals.items() if r == 25]       # dry ring (cwsi 0.9), smart-2
    normal = [v for (r, _), v in vals.items() if r == 10]    # smart-1 ring, normal cwsi
    assert min(dry) == round(mm * 1.5, 1)                   # clipped at 1.5x
    assert all(abs(v - mm) <= 0.05 * mm for v in normal)   # cwsi noise is +-0.03
    assert all(v == round(v, 1) for v in vals.values())


def test_water_need_empty_when_weather_missing(env):
    client, _, _ = env
    gj = client.get("/api/layers/water_need?lang=en").json()
    assert gj["features"] == [] and "weather" in gj["message"]


def test_water_today_without_canopy_photos_estimates_stage(env):
    client, db, _ = env
    _add_weather(db)
    con = hubdb.connect(db)
    con.execute("UPDATE photos SET kind='cheap'")      # no smart-unit canopy data
    con.commit()
    con.close()
    j = client.get("/api/water/today?lang=en").json()
    assert j["available"] is True and j["mm"] > 0
    assert j["stage_estimated"] is True
    assert "stage estimated from planting date" in j["reason"]
    days = (datetime.now(UTC) + timedelta(hours=2)).date() - CFG.planting_date
    from pivoteye.hub.dashboard import estimate_stage
    assert j["stage"] == estimate_stage(days.days).value
    assert [estimate_stage(d).value for d in (20, 21, 35, 36, 60, 61, 100, 101)] == [
        "pre_emergence", "emergence", "emergence", "canopy_development",
        "canopy_development", "tuber_bulking", "tuber_bulking", "senescence"]


def test_all_data_endpoints_ok_on_empty_db(tmp_path):
    from pivoteye.hub.dashboard import LAYERS
    client = TestClient(create_app(CFG, tmp_path / "e.db", tmp_path / "d"))
    for m in LAYERS:
        r = client.get(f"/api/layers/{m}")
        assert r.status_code == 200, m
        assert r.json()["features"] == []
    for url in ("/api/hotspots", "/api/water/today", "/api/blight", "/api/passes",
                "/api/traps", "/"):
        assert client.get(url).status_code == 200, url
    assert client.get("/api/hotspots").json()["hotspots"] == []


def test_hotspot_trend_growing_over_two_passes(tmp_path):
    db = tmp_path / "g.db"
    client = TestClient(create_app(CFG, db, tmp_path / "d"))
    con = hubdb.connect(db)
    now = hubdb.iso(datetime.now(UTC))
    for pid, hot in ((1, 3), (2, 7)):
        con.execute("INSERT INTO passes VALUES(?,?,0,360,359,?)", (pid, now, now))
        for s in range(sectors_in_ring(5)):
            con.execute("INSERT INTO cells VALUES(?,?,?,?,?)",
                        (pid, 5, s, "disease_score", 0.9 if s < hot else 0.05))
    con.commit()
    con.close()
    h = client.get("/api/hotspots?lang=en").json()["hotspots"]
    assert len(h) == 1 and h[0]["trend"] == "growing" and len(h[0]["cells"]) == 7
    first = client.get("/api/hotspots?pass_id=1").json()["hotspots"]
    assert first[0]["trend"] == "new"


def test_ring_hotspot_omits_bearing(tmp_path):
    fs = _fake_season()
    cfg = load_config(str(ROOT / "farm.example.yaml"))
    db, data = tmp_path / "f.db", tmp_path / "data"
    fs.build_season(cfg, db, data)
    spots = TestClient(create_app(cfg, db, data)).get("/api/hotspots?lang=en").json()["hotspots"]
    ring = [s for s in spots if s["kind"] == "ring"][0]
    patch = [s for s in spots if s["kind"] == "patch"][0]
    assert ring["bearing_deg"] is None and "bearing" not in ring["directions"]
    assert patch["bearing_deg"] is not None and "bearing" in patch["directions"]


def test_js_escapes_quotes_and_canopy_is_cached(env):
    client, db, _ = env
    js = client.get("/static/app.js").text
    assert "&quot;" in js and "&#39;" in js
    _add_weather(db)
    assert client.get("/api/water/today").json()["available"] is True
    con = hubdb.connect(db)
    con.execute("UPDATE photos SET kind='cheap'")
    con.commit()
    con.close()
    # within the TTL the cached canopy is reused, so the stage is not re-estimated
    assert client.get("/api/water/today").json()["stage_estimated"] is False


def test_weak_detections_do_not_make_hotspots(tmp_path):
    db = tmp_path / "w.db"
    client = TestClient(create_app(CFG, db, tmp_path / "d"))
    con = hubdb.connect(db)
    now = hubdb.iso(datetime.now(UTC))
    con.execute("INSERT INTO passes VALUES(1,?,0,360,359,?)", (now, now))
    for ring in (4, 5, 6):
        for s in range(sectors_in_ring(ring)):
            weak = ring == 5 and s < 6            # scores 0.45: below the 0.5 cut-off
            strong = ring == 6 and s < 4
            v = 0.45 if weak else 0.8 if strong else 0.02
            con.execute("INSERT INTO cells VALUES(1,?,?,?,?)", (ring, s, "pest_score", v))
    con.commit()
    con.close()
    spots = client.get("/api/hotspots?lang=en").json()["hotspots"]
    assert len(spots) == 1
    assert {(c["ring"], c["sector"]) for c in spots[0]["cells"]} == {(6, s) for s in range(4)}
    layer = client.get("/api/layers/pest_score").json()["features"]
    assert any(f["properties"]["value"] == 0.45 for f in layer)   # map keeps raw values


def test_traps_daily_max_and_new_today(tmp_path):
    cfg = FarmConfig(**{**CFG.__dict__, "units": CFG.units + [UnitConfig("trap-2", "trap", 0.0)]})
    db = tmp_path / "t.db"
    client = TestClient(create_app(cfg, db, tmp_path / "d"))
    local_noon = datetime.combine((datetime.now(UTC) + timedelta(hours=2)).date(),
                                  datetime.min.time(), UTC) + timedelta(hours=10)  # 12:00 local
    rows = [(0, "trap-1", 5), (0, "trap-1", 9), (1, "trap-1", 4), (1, "trap-1", 2),
            (1, "trap-2", 10), (0, "trap-2", 3)]
    con = hubdb.connect(db)
    for days_ago, unit, n in rows:
        ts = local_noon - timedelta(days=days_ago, hours=days_ago and 0 or 0) \
            - timedelta(minutes=n)        # distinct times on the same local day
        con.execute("INSERT INTO trap_counts VALUES(?,?,?)", (hubdb.iso(ts), unit, n))
    con.commit()
    con.close()
    t = client.get("/api/traps").json()
    assert t["units"]["trap-1"][-1] == 9 and t["units"]["trap-1"][-2] == 4   # max, not sum
    assert t["new_today"] == {"trap-1": 5, "trap-2": 3}     # trap-2 card was replaced


def test_water_reason_and_run_hours_in_arabic(env):
    client, db, _ = env
    _add_weather(db)
    ar = client.get("/api/water/today?lang=ar").json()
    assert ar["available"] is True
    assert ar["reason"].startswith("استهلاك المحصول")
    assert ar["run_hours"] == round(CFG.rotation_hours_at_100pct * 100 / ar["pivot_percent"], 1)
    en = client.get("/api/water/today?lang=en").json()
    assert en["reason"].startswith("crop use")


def test_health_endpoint(env, monkeypatch):
    client, db, _ = env
    con = hubdb.connect(db)
    now = datetime.now(UTC)
    con.execute("INSERT INTO weather(ts,temp_c) VALUES(?,?)", (hubdb.iso(now), 20.0))
    con.execute("UPDATE photos SET processed=1")
    con.execute("UPDATE photos SET processed=0, image='color' WHERE id IN ('p-1','p-2')")
    con.commit()
    con.close()
    h = client.get("/api/health?lang=en").json()
    assert h["disk_free_bytes"] > 0 and 0 < h["disk_free_pct"] <= 100
    assert h["backlog"] == 2
    assert set(h["last_photo"]) == {"smart-1"}
    assert hubdb.parse_ts(h["last_weather_ts"]) == hubdb.parse_ts(hubdb.iso(now))
    assert h["disk_low"] is False and h["warning"] is None

    import shutil
    from collections import namedtuple
    du = namedtuple("du", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: du(1000, 950, 50))
    low = client.get("/api/health?lang=ar").json()
    assert low["disk_low"] is True and low["disk_free_pct"] == 5.0
    assert low["warning"] == i18n.t("health_disk_low", "ar", pct="5.0")


def test_health_on_empty_db(tmp_path):
    h = TestClient(create_app(CFG, tmp_path / "e.db", tmp_path / "d")).get("/api/health").json()
    assert h["backlog"] == 0 and h["last_photo"] == {} and h["last_weather_ts"] is None


def test_passes_flag_cells(env):
    client, db, _ = env
    con = hubdb.connect(db)
    now = hubdb.iso(datetime.now(UTC))
    con.execute("INSERT INTO passes VALUES(2,?,0,0,0,?)", (now, now))   # no cells yet
    con.commit()
    con.close()
    ps = client.get("/api/passes").json()
    assert [(p["pass_id"], p["has_cells"]) for p in ps] == [(1, True), (2, False)]


def test_photo_thumbnail_and_gzip(env):
    client, db, data = env
    big = data / "photos" / "big.jpg"
    import cv2
    import numpy as np
    cv2.imwrite(str(big), np.full((1200, 1600, 3), 120, np.uint8))
    con = hubdb.connect(db)
    con.execute("UPDATE photos SET path=? WHERE id='p-3'", (str(big),))
    con.commit()
    con.close()
    r = client.get("/photos/p-3?thumb=1")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
    assert max(img.shape[:2]) == 480 and img.shape[:2] == (360, 480)
    full = client.get("/photos/p-3")
    assert full.content == big.read_bytes()
    spots = client.get("/api/hotspots").json()["hotspots"]
    assert all(u.endswith("?thumb=1") for s in spots for u in s["thumbs"])
    gz = client.get("/api/layers/disease_score", headers={"Accept-Encoding": "gzip"})
    assert gz.headers.get("content-encoding") == "gzip"
