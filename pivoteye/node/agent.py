"""Node agent: decides when to shoot, captures, computes indices, queues uploads."""
from __future__ import annotations

import argparse
import json
import logging
import tempfile
import time
from datetime import datetime, timedelta, UTC
from pathlib import Path
from typing import Protocol

import cv2
import httpx
import numpy as np

from pivoteye.config import FarmConfig, UnitConfig, end_tower_id, load_config
from pivoteye.node.indices import cwsi as compute_cwsi, ndvi, plant_mask
from pivoteye.node.outbox import Outbox
from pivoteye.node.trigger import is_daylight, should_capture

log = logging.getLogger(__name__)

NO_GPS_INTERVAL = timedelta(minutes=5)
MIN_COVER_FOR_CWSI = 30.0   # % plant pixels; below this soil dominates the thermal frame


class Camera(Protocol):
    def capture(self, path: Path) -> None: ...


class Thermal(Protocol):
    def read_c(self) -> np.ndarray: ...  # 120x160, degrees C


class AirSensor(Protocol):
    def read(self) -> tuple[float, float]: ...  # (degrees C, RH %)


class AngleSource(Protocol):
    def angle(self) -> float | None: ...


def _red_channel(path: Path) -> np.ndarray:
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"cannot read image {path}")
    return img[:, :, 2]  # OpenCV is BGR


def _smart_indices(color_path: Path, nir_path: Path) -> tuple[float | None, float]:
    """(ndvi_mean over plant pixels or None, canopy cover %).

    nir = red channel of the NoIR camera (IR-pass filter fitted); red = red
    channel of the colour camera.
    """
    red = _red_channel(color_path)
    nir = _red_channel(nir_path)
    h, w = min(red.shape[0], nir.shape[0]), min(red.shape[1], nir.shape[1])
    red = cv2.resize(red, (w, h), interpolation=cv2.INTER_AREA)
    nir = cv2.resize(nir, (w, h), interpolation=cv2.INTER_AREA)
    nd = ndvi(nir, red)
    mask = plant_mask(nd)
    n = int(mask.sum())
    mean = float(nd[mask].mean()) if n else None
    return mean, 100.0 * n / mask.size


def _wants_capture(state: dict, angle: float | None, radius_m: float, now: datetime) -> bool:
    if angle is None:  # no GPS: fall back to one photo per 5 minutes
        last = state.get("last_capture_ts")
        return last is None or now - last >= NO_GPS_INTERVAL
    return should_capture(state.get("last_angle"), angle, radius_m)


def _trap_due(state: dict, now: datetime, interval_h: float) -> bool:
    """Traps are stationary: one photo every interval_h hours, angle ignored."""
    last = state.get("last_capture_ts")
    return last is None or now - last >= timedelta(hours=interval_h)


def _try(what: str, fn):
    """Run fn(); on failure log it and return None (that image is skipped)."""
    try:
        return fn()
    except Exception:
        log.exception("%s failed; skipping it for this capture", what)
        return None


def run_once(unit: UnitConfig, state: dict, devices: dict, outbox: Outbox,
             now: datetime, cfg: FarmConfig) -> bool:
    """One loop iteration. Returns True if a capture was queued."""
    if not is_daylight(now, cfg.center_lat, cfg.center_lon):
        return False
    if unit.kind == "trap":
        angle = None
        if not _trap_due(state, now, cfg.trap_interval_h):
            return False
    else:
        angle = devices["angle"].angle()
        if not _wants_capture(state, angle, unit.radius_m, now):
            return False

    ts = now.astimezone(UTC)
    capture_id = f"{unit.unit_id}-{ts:%Y%m%dT%H%M%S}{ts.microsecond // 1000:03d}"
    meta: dict = {"unit_id": unit.unit_id, "kind": unit.kind, "ts": ts.isoformat(),
                  "angle": angle, "radius_m": unit.radius_m, "capture_id": capture_id}

    with tempfile.TemporaryDirectory(prefix="pivoteye-") as tmp:
        tmp = Path(tmp)
        files = {"color": tmp / f"{capture_id}-color.jpg"}
        devices["camera"].capture(files["color"])
        if unit.kind == "smart":
            meta.update(_smart_capture(capture_id, tmp, files, devices))
        for image, path in files.items():  # color first: it is queued before nir/thermal
            outbox.add(path, {**meta, "image": image})

    state["last_capture_ts"] = now
    if angle is not None:
        state["last_angle"] = angle
    return True


def _smart_capture(capture_id: str, tmp: Path, files: dict, devices: dict) -> dict:
    """NIR + thermal + air for a smart unit; a failing device only drops its own image."""
    nir_path = tmp / f"{capture_id}-nir.jpg"
    if _try("NIR capture", lambda: devices["nir_camera"].capture(nir_path) or True):
        files["nir"] = nir_path
    thermal = _try("thermal read",
                   lambda: np.asarray(devices["thermal"].read_c(), dtype=np.float32))
    if thermal is not None:
        files["thermal"] = tmp / f"{capture_id}-thermal.npy"
        np.save(files["thermal"], thermal)

    ndvi_mean = cover = None
    if "nir" in files:
        res = _try("NDVI", lambda: _smart_indices(files["color"], files["nir"]))
        if res is not None:
            ndvi_mean, cover = res
    # canopy is the cooler part of the frame; hot soil would pull a plain mean up
    canopy_c = float(np.percentile(thermal, 25)) if thermal is not None else None
    air = _try("air sensor read", devices["air"].read)
    air_c, rh = air if air is not None else (None, None)
    cwsi = None
    if canopy_c is not None and air_c is not None and cover is not None             and cover >= MIN_COVER_FOR_CWSI:
        cwsi = compute_cwsi(canopy_c, air_c, rh)
    return dict(ndvi_mean=ndvi_mean, canopy_cover_pct=cover, canopy_c=canopy_c,
                air_c=air_c, rh=rh, cwsi=cwsi)


def make_sender(hub_url: str, client: httpx.Client | None = None):
    client = client or httpx.Client(timeout=httpx.Timeout(30.0, connect=5.0))

    def send(path: Path, meta: dict) -> bool:
        try:
            with open(path, "rb") as f:
                r = client.post(f"{hub_url.rstrip('/')}/api/upload",
                                files={"file": (path.name, f)},
                                data={"meta": json.dumps(meta)})
            return r.status_code == 201
        except Exception:
            log.warning("upload of %s failed", path.name, exc_info=True)
            return False

    return send


def build_devices(unit: UnitConfig, cfg: FarmConfig) -> dict:
    """Only the end-tower smart unit has GPS; every other moving unit asks the hub.
    Traps are stationary and need no angle."""
    from pivoteye.node import hardware as hw
    if unit.kind == "trap":
        return {"camera": hw.PiCamera(0)}
    if unit.unit_id == end_tower_id(cfg):
        angle = hw.GpsAngle(cfg.center_lat, cfg.center_lon)
    else:
        angle = hw.HubAngle(cfg.hub_url)
    if unit.kind == "smart":
        return {"camera": hw.PiCamera(0), "nir_camera": hw.PiCamera(1), "thermal": hw.Lepton(),
                "air": hw.SHT45(), "angle": angle}
    return {"camera": hw.PiCamera(0), "angle": angle}


class BenchAngle:
    """Simulated pivot angle for bench tests: advances step_deg on every read."""

    def __init__(self, step_deg: float, start_deg: float = 0.0):
        self.step = step_deg
        self.next = start_deg % 360.0

    def angle(self) -> float:
        a = self.next
        self.next = (self.next + self.step) % 360.0
        return a


def apply_bench_angle(devices: dict, step_deg: float) -> dict:
    """Swap the angle source for a BenchAngle when step_deg > 0 (traps have none)."""
    if step_deg > 0 and "angle" in devices:
        return {**devices, "angle": BenchAngle(step_deg)}
    return devices


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--unit", required=True)
    ap.add_argument("--outbox", default="/var/lib/pivoteye/outbox")
    ap.add_argument("--max-gb", type=float, default=8.0)
    ap.add_argument("--bench-angle-step", type=float, default=0.0,
                    help="bench test only: simulate the pivot turning this many degrees per 10 s")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)

    cfg = load_config(args.config)
    unit = next((u for u in cfg.units if u.unit_id == args.unit), None)
    if unit is None:
        known = ", ".join(u.unit_id for u in cfg.units)
        raise SystemExit(f"unknown unit {args.unit!r}; known units: {known}")
    try:
        devices = apply_bench_angle(build_devices(unit, cfg), args.bench_angle_step)
    except Exception:
        log.exception("could not initialise devices for %s", unit.unit_id)
        raise SystemExit(1)
    outbox = Outbox(Path(args.outbox), int(args.max_gb * 1e9))
    send = make_sender(cfg.hub_url)
    state: dict = {}
    last_flush = -60.0
    while True:
        try:
            run_once(unit, state, devices, outbox, datetime.now(UTC), cfg=cfg)
        except Exception:
            log.exception("capture iteration failed")
        if time.monotonic() - last_flush >= 60:
            last_flush = time.monotonic()
            try:
                outbox.flush(send)
                outbox.prune()
            except Exception:
                log.exception("flush failed")
        time.sleep(10)


if __name__ == "__main__":
    main()
