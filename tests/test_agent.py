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


# ---- final-review fixes ------------------------------------------------------

def test_build_devices_gps_only_on_end_tower(monkeypatch):
    from pivoteye.node import agent, hardware as hw

    class Dev:
        def __init__(self, *a, **k):
            self.args = a

    for name in ("PiCamera", "Lepton", "SHT45"):
        monkeypatch.setattr(hw, name, type(name, (Dev,), {}))
    monkeypatch.setattr(hw, "GpsAngle", type("GpsAngle", (Dev,), {}))
    monkeypatch.setattr(hw, "HubAngle", type("HubAngle", (Dev,), {}))
    units = [UnitConfig("smart-1", "smart", 100.0), UnitConfig("smart-2", "smart", 250.0),
             UnitConfig("smart-3", "smart", 400.0), UnitConfig("cheap-01", "cheap", 12.0),
             UnitConfig("trap-1", "trap", 0.0)]
    cfg = FarmConfig(**{**CFG.__dict__, "units": units})
    kinds = {u.unit_id: type(agent.build_devices(u, cfg).get("angle")).__name__ for u in units}
    assert kinds == {"smart-1": "HubAngle", "smart-2": "HubAngle", "smart-3": "GpsAngle",
                     "cheap-01": "HubAngle", "trap-1": "NoneType"}
    smart2 = agent.build_devices(units[1], cfg)
    assert {"camera", "nir_camera", "thermal", "air"} <= set(smart2)


class ExplodingAngle:
    def angle(self):
        raise AssertionError("traps must not read an angle")


def test_trap_uses_time_rule_only(tmp_path):
    box = Outbox(tmp_path / "box", 10**9)
    trap = UnitConfig("trap-1", "trap", 0.0)
    dev = {"camera": FakeCamera((0, 220, 255)), "angle": ExplodingAngle()}
    morning = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)          # 08:00 local
    state = {}
    assert run_once(trap, state, dev, box, morning, cfg=CFG)
    assert not run_once(trap, state, dev, box, morning + timedelta(hours=1), cfg=CFG)
    assert not run_once(trap, state, dev, box, morning + timedelta(hours=5, minutes=59), cfg=CFG)
    assert run_once(trap, state, dev, box, morning + timedelta(hours=6), cfg=CFG)
    assert not run_once(trap, {}, dev, box, NIGHT, cfg=CFG)     # daylight only
    metas = pending_metas(box)
    assert len(metas) == 2 and all(m["angle"] is None and m["kind"] == "trap" for m in metas)


def test_trap_interval_from_config(tmp_path):
    box = Outbox(tmp_path / "box", 10**9)
    trap = UnitConfig("trap-1", "trap", 0.0)
    cfg = FarmConfig(**{**CFG.__dict__, "trap_interval_h": 2.0})
    dev = {"camera": FakeCamera((0, 220, 255))}
    state = {}
    morning = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
    assert run_once(trap, state, dev, box, morning, cfg=cfg)
    assert run_once(trap, state, dev, box, morning + timedelta(hours=2), cfg=cfg)


class SoilThermal:
    """60% hot soil (45 C), 40% canopy (25 C)."""
    def read_c(self):
        f = np.full((120, 160), 45.0, dtype=np.float32)
        f[:48, :] = 25.0
        return f


def test_canopy_temp_is_25th_percentile(tmp_path):
    box = Outbox(tmp_path / "box", 10**9)
    dev = {**smart_devices([10.0]), "thermal": SoilThermal()}
    assert run_once(SMART, {}, dev, box, DAY, cfg=CFG)
    m = pending_metas(box)[0]
    assert m["canopy_c"] == 25.0
    assert m["cwsi"] is not None


def test_cwsi_none_when_canopy_cover_low(tmp_path):
    box = Outbox(tmp_path / "box", 10**9)
    dev = {**smart_devices([10.0]), "nir_camera": FakeCamera((50, 200, 50))}  # NDVI 0
    assert run_once(SMART, {}, dev, box, DAY, cfg=CFG)
    m = pending_metas(box)[0]
    assert m["canopy_cover_pct"] < 30
    assert m["canopy_c"] == 30.0 and m["cwsi"] is None


class Broken:
    def capture(self, path):
        raise RuntimeError("camera gone")

    def read_c(self):
        raise TimeoutError("Lepton frame incomplete")


def test_smart_nir_failure_keeps_color_and_thermal(tmp_path):
    box = Outbox(tmp_path / "box", 10**9)
    dev = {**smart_devices([10.0]), "nir_camera": Broken()}
    assert run_once(SMART, {}, dev, box, DAY, cfg=CFG)
    metas = pending_metas(box)
    assert [m["image"] for m in metas] == ["color", "thermal"]     # color queued first
    assert metas[0]["ndvi_mean"] is None and metas[0]["canopy_c"] == 30.0


def test_smart_thermal_failure_keeps_color_and_nir(tmp_path):
    box = Outbox(tmp_path / "box", 10**9)
    dev = {**smart_devices([10.0]), "thermal": Broken()}
    assert run_once(SMART, {}, dev, box, DAY, cfg=CFG)
    metas = pending_metas(box)
    assert [m["image"] for m in metas] == ["color", "nir"]
    assert metas[0]["ndvi_mean"] > 0.5 and metas[0]["canopy_c"] is None
    assert metas[0]["cwsi"] is None


def test_capture_id_has_milliseconds(tmp_path):
    box = Outbox(tmp_path / "box", 10**9)
    dev = {"camera": FakeCamera((50, 200, 50)), "angle": FakeAngle([None, None])}
    t = DAY.replace(microsecond=123456)
    assert run_once(CHEAP, {}, dev, box, t, cfg=CFG)
    assert run_once(CHEAP, {}, dev, box, t + timedelta(milliseconds=500), cfg=CFG)
    ids = [m["capture_id"] for m in pending_metas(box)]
    assert ids == ["cheap-01-20261201T100000123", "cheap-01-20261201T100000623"]


def test_hub_angle_ignores_stale_angle(monkeypatch):
    import httpx
    from pivoteye.node.hardware import HubAngle
    reply = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return reply

    monkeypatch.setattr(httpx, "get", lambda *a, **k: Resp())
    ha = HubAngle("http://hub.local:8000")
    now = datetime.now(UTC)
    reply.update(angle=42.0, ts=(now - timedelta(minutes=1)).isoformat())
    assert ha.angle() == 42.0
    reply.update(angle=42.0, ts=(now - timedelta(minutes=6)).isoformat())
    assert ha.angle() is None
    reply.update(angle=42.0, ts=None)
    assert ha.angle() is None


def test_bench_angle_advances_and_wraps():
    from pivoteye.node.agent import BenchAngle
    a = BenchAngle(step_deg=100.0, start_deg=200.0)
    assert [a.angle() for _ in range(3)] == [200.0, 300.0, 40.0]


def test_apply_bench_angle_replaces_angle_device_only_for_moving_units():
    from pivoteye.node.agent import BenchAngle, apply_bench_angle
    moving = apply_bench_angle({"camera": "cam", "angle": "gps"}, 2.0)
    assert isinstance(moving["angle"], BenchAngle) and moving["camera"] == "cam"
    trap = apply_bench_angle({"camera": "cam"}, 2.0)
    assert "angle" not in trap
    unchanged = apply_bench_angle({"camera": "cam", "angle": "gps"}, 0.0)
    assert unchanged["angle"] == "gps"
