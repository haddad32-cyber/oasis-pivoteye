"""End to end: node agents -> real Outbox -> HTTP upload -> worker -> dashboard APIs."""
import json
from datetime import date, datetime, timedelta, UTC
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient

from pivoteye.config import FarmConfig, UnitConfig
from pivoteye.hub import db as hubdb
from pivoteye.hub.app import create_app
from pivoteye.hub.disease import Detection
from pivoteye.hub.worker import process_new
from pivoteye.node.agent import make_sender, run_once
from pivoteye.node.outbox import Outbox

END = UnitConfig("smart-3", "smart", 400.0)       # end tower (largest smart radius): GPS
SMART = UnitConfig("smart-1", "smart", 100.0)     # no GPS: angle from the hub
CHEAP = UnitConfig("cheap-01", "cheap", 12.0)
TRAP = UnitConfig("trap-1", "trap", 0.0)
CFG = FarmConfig(
    center_lat=30.4, center_lon=30.2, pivot_length_m=450, cell_m=10,
    units=[SMART, END, CHEAP, TRAP], hub_url="http://testserver", mm_at_100pct=4.0,
    planting_date=date(2026, 10, 15), tower_radii_m=[100.0, 250.0, 400.0])
# 12:00 local today: always daylight at the farm, and inside the 14-day trap window
BASE = datetime.combine(datetime.now(UTC).date(), datetime.min.time(), UTC) + timedelta(hours=10)
BLIGHT_GREEN = 230        # smart-1's camera colour; the fake detector flags it


class Cam:
    def __init__(self, bgr):
        self.bgr = bgr

    def capture(self, path: Path) -> None:
        cv2.imwrite(str(path), np.full((48, 64, 3), self.bgr, np.uint8))


class TrapCam:
    def capture(self, path: Path) -> None:
        img = np.zeros((300, 400, 3), np.uint8)
        img[:] = (0, 220, 255)                       # yellow card
        for i in range(3):
            cv2.circle(img, (60 + i * 80, 120), 6, (0, 0, 0), -1)
        cv2.imwrite(str(path), img)


class Thermal:
    def read_c(self):
        return np.full((120, 160), 31.0, np.float32)


class Air:
    def read(self):
        return 29.0, 35.0


class Angles:
    def __init__(self, fn):
        self.fn, self.k = fn, 0

    def angle(self):
        return self.fn(self.k)


class Det:
    def detect(self, img):
        if abs(int(img[..., 1].mean()) - BLIGHT_GREEN) < 10:
            return [Detection("late_blight", 0.9, (1, 1, 20, 20), True)]
        return []


def smart_devices(bgr, angle):
    return {"camera": Cam(bgr), "nir_camera": Cam((0, 0, 220)), "thermal": Thermal(),
            "air": Air(), "angle": angle}


def test_end_to_end(tmp_path):
    db_path, data = tmp_path / "hub.db", tmp_path / "data"
    client = TestClient(create_app(CFG, db_path, data))
    end_angle = Angles(lambda k: 10.0 + 1.2 * k)             # 8.4 m per minute at 400 m
    nodes = {
        END: smart_devices((60, 180, 60), end_angle),
        SMART: smart_devices((40, BLIGHT_GREEN, 40), Angles(lambda k: None)),
        CHEAP: {"camera": Cam((70, 160, 70)), "angle": Angles(lambda k: None)},
        TRAP: {"camera": TrapCam()},
    }
    boxes = {u: Outbox(tmp_path / f"box-{u.unit_id}", 10**9) for u in nodes}
    states = {u: {} for u in nodes}
    for k in range(31):
        end_angle.k = k
        for u, dev in nodes.items():
            run_once(u, states[u], dev, boxes[u], BASE + timedelta(minutes=k), cfg=CFG)

    send = make_sender(CFG.hub_url, client)
    # units without GPS upload first, so the end tower's photos must back-fill their angles
    for u in (SMART, CHEAP, TRAP, END):
        boxes[u].flush(send)
        assert not list(boxes[u].pending.glob("*.json")), u.unit_id

    con = hubdb.connect(db_path)
    try:
        while process_new(con, Det(), CFG, data):
            pass
        photos = con.execute("SELECT unit_id, image, angle FROM photos").fetchall()
    finally:
        con.close()
    by_unit = {}
    for r in photos:
        by_unit.setdefault(r["unit_id"], []).append(r)
    assert set(by_unit) == {"smart-1", "smart-3", "cheap-01", "trap-1"}
    assert {r["image"] for r in by_unit["smart-3"]} == {"color", "nir", "thermal"}
    # every moving unit's photo got an angle from the end tower's track
    assert all(r["angle"] is not None for u in ("smart-1", "cheap-01") for r in by_unit[u])
    assert all(r["angle"] is None for r in by_unit["trap-1"])

    passes = client.get("/api/passes").json()
    assert passes and passes[-1]["has_cells"]
    cw = client.get("/api/layers/cwsi").json()["features"]
    assert {f["properties"]["ring"] for f in cw} == {10, 40}       # both smart units

    spots = client.get("/api/hotspots?lang=en").json()["hotspots"]
    blight = [s for s in spots if s["metric"] == "disease_score"]
    assert blight and all(c["ring"] == 10 for c in blight[0]["cells"])
    assert blight[0]["suspected"] and blight[0]["labels"] == ["late_blight"]
    assert blight[0]["thumbs"][0].endswith("?thumb=1")
    assert client.get(blight[0]["thumbs"][0]).status_code == 200

    traps = client.get("/api/traps").json()
    assert sum(traps["units"]["trap-1"]) == 3

    health = client.get("/api/health").json()
    assert set(health["last_photo"]) == {"smart-1", "smart-3", "cheap-01", "trap-1"}
    assert health["backlog"] == 0
    con = hubdb.connect(db_path)
    try:
        meta = json.loads(con.execute("SELECT meta_json FROM photos"
                                      " WHERE unit_id='smart-1' AND image='color'").fetchone()[0])
    finally:
        con.close()
    assert meta["processed"] is True and meta["cwsi"] is not None
