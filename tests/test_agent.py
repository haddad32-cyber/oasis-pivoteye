from datetime import datetime, timedelta, UTC
from pathlib import Path

import cv2
import numpy as np

from pivoteye.config import FarmConfig, UnitConfig
from pivoteye.node.agent import run_once
from pivoteye.node.outbox import Outbox
from datetime import date

DAY = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)    # near solar noon at the farm
NIGHT = datetime(2026, 12, 1, 22, 0, tzinfo=UTC)

CFG = FarmConfig(
    center_lat=30.4, center_lon=30.2, pivot_length_m=450, cell_m=10, units=[],
    hub_url="http://hub.local:8000", mm_at_100pct=4.0, planting_date=date(2026, 10, 15),
)
SMART = UnitConfig("smart-1", "smart", 100.0)
CHEAP = UnitConfig("cheap-01", "cheap", 12.0)


class FakeCamera:
    def __init__(self, bgr):
        self.bgr = bgr

    def capture(self, path: Path) -> None:
        cv2.imwrite(str(path), np.full((32, 48, 3), self.bgr, dtype=np.uint8))


class FakeThermal:
    def read_c(self):
        return np.full((120, 160), 30.0, dtype=np.float32)


class FakeAir:
    def read(self):
        return 28.0, 30.0


class FakeAngle:
    def __init__(self, seq):
        self.seq = list(seq)

    def angle(self):
        return self.seq.pop(0)


def smart_devices(angles):
    return {
        "camera": FakeCamera((50, 200, 50)),       # BGR: red channel 50
        "nir_camera": FakeCamera((0, 0, 200)),     # red channel 200 -> NDVI 0.6
        "thermal": FakeThermal(),
        "air": FakeAir(),
        "angle": FakeAngle(angles),
    }


def pending_metas(box: Outbox):
    import json
    return [json.loads(p.read_text())["meta"] for p in sorted(box.pending.glob("*.json"))]


def test_smart_unit_captures_with_cwsi(tmp_path):
    box = Outbox(tmp_path / "box", 10**9)
    assert run_once(SMART, {}, smart_devices([10.0]), box, DAY, cfg=CFG)
    metas = pending_metas(box)
    assert sorted(m["image"] for m in metas) == ["color", "nir", "thermal"]
    assert len({m["capture_id"] for m in metas}) == 1
    m = metas[0]
    assert m["unit_id"] == "smart-1" and m["kind"] == "smart"
    assert m["ndvi_mean"] > 0.5
    assert m["canopy_cover_pct"] > 90
    assert m["canopy_c"] == 30.0 and m["air_c"] == 28.0 and m["rh"] == 30.0
    assert m["cwsi"] is not None
    assert m["ts"].endswith("+00:00") and m["angle"] == 10.0 and m["radius_m"] == 100.0


def test_cheap_unit_captures_color_only(tmp_path):
    box = Outbox(tmp_path / "box", 10**9)
    dev = {"camera": FakeCamera((50, 200, 50)), "angle": FakeAngle([10.0])}
    assert run_once(CHEAP, {}, dev, box, DAY, cfg=CFG)
    metas = pending_metas(box)
    assert len(metas) == 1 and metas[0]["image"] == "color"
    assert "cwsi" not in metas[0] and "ndvi_mean" not in metas[0]


def test_night_no_capture(tmp_path):
    box = Outbox(tmp_path / "box", 10**9)
    dev = {"camera": FakeCamera((50, 200, 50)), "angle": FakeAngle([10.0])}
    assert not run_once(CHEAP, {}, dev, box, NIGHT, cfg=CFG)
    assert pending_metas(box) == []


def test_no_gps_uses_time_rule(tmp_path):
    box = Outbox(tmp_path / "box", 10**9)
    dev = {"camera": FakeCamera((50, 200, 50)), "angle": FakeAngle([None] * 3)}
    state = {}
    assert run_once(CHEAP, state, dev, box, DAY, cfg=CFG)
    assert not run_once(CHEAP, state, dev, box, DAY + timedelta(minutes=1), cfg=CFG)
    assert run_once(CHEAP, state, dev, box, DAY + timedelta(minutes=6), cfg=CFG)
    assert len(pending_metas(box)) == 2
    assert pending_metas(box)[0]["angle"] is None


def test_gps_step_rule(tmp_path):
    box = Outbox(tmp_path / "box", 10**9)
    dev = {"camera": FakeCamera((50, 200, 50)), "angle": FakeAngle([10.0, 10.0, 12.0])}
    far = UnitConfig("cheap-36", "cheap", 400.0)
    state = {}
    assert run_once(far, state, dev, box, DAY, cfg=CFG)
    assert not run_once(far, state, dev, box, DAY + timedelta(seconds=10), cfg=CFG)
    assert run_once(far, state, dev, box, DAY + timedelta(seconds=20), cfg=CFG)  # 2 deg ~ 14 m


def _sender(handler):
    import httpx
    from pivoteye.node.agent import make_sender
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return make_sender("http://hub.local:8000", client)


def test_make_sender_status_and_errors(tmp_path):
    import httpx
    f = tmp_path / "a.jpg"
    f.write_bytes(b"x")
    seen = {}

    def ok(req):
        seen["url"] = str(req.url)
        seen["body"] = req.read()
        return httpx.Response(201)

    assert _sender(ok)(f, {"unit_id": "u"}) is True
    assert seen["url"] == "http://hub.local:8000/api/upload"
    assert b'name="file"' in seen["body"] and b'name="meta"' in seen["body"]
    assert _sender(lambda r: httpx.Response(500))(f, {}) is False
    assert _sender(lambda r: httpx.Response(200))(f, {}) is False

    def boom(req):
        raise httpx.ConnectError("down")

    assert _sender(boom)(f, {}) is False
