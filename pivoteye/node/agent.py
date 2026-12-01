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

from pivoteye.config import FarmConfig, UnitConfig, load_config
from pivoteye.node.indices import cwsi as compute_cwsi, ndvi, plant_mask
from pivoteye.node.outbox import Outbox
from pivoteye.node.trigger import is_daylight, should_capture

log = logging.getLogger(__name__)

NO_GPS_INTERVAL = timedelta(minutes=5)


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


def run_once(unit: UnitConfig, state: dict, devices: dict, outbox: Outbox,
             now: datetime, cfg: FarmConfig) -> bool:
    """One loop iteration. Returns True if a capture was queued."""
    if not is_daylight(now, cfg.center_lat, cfg.center_lon):
        return False
    angle = devices["angle"].angle()
    if not _wants_capture(state, angle, unit.radius_m, now):
        return False

    ts = now.astimezone(UTC)
    capture_id = f"{unit.unit_id}-{ts:%Y%m%dT%H%M%S}"
    meta: dict = {"unit_id": unit.unit_id, "kind": unit.kind, "ts": ts.isoformat(),
                  "angle": angle, "radius_m": unit.radius_m, "capture_id": capture_id}
    smart = unit.kind == "smart"

    with tempfile.TemporaryDirectory(prefix="pivoteye-") as tmp:
        tmp = Path(tmp)
        files = {"color": tmp / f"{capture_id}-color.jpg"}
        devices["camera"].capture(files["color"])
        if smart:
            files["nir"] = tmp / f"{capture_id}-nir.jpg"
            devices["nir_camera"].capture(files["nir"])
            thermal = np.asarray(devices["thermal"].read_c(), dtype=np.float32)
            files["thermal"] = tmp / f"{capture_id}-thermal.npy"
            np.save(files["thermal"], thermal)
            ndvi_mean, cover = _smart_indices(files["color"], files["nir"])
            canopy_c = float(thermal.mean())
            try:
                air_c, rh = devices["air"].read()
            except Exception:
                log.exception("air sensor read failed")
                air_c = rh = None
            meta.update(ndvi_mean=ndvi_mean, canopy_cover_pct=cover, canopy_c=canopy_c,
                        air_c=air_c, rh=rh,
                        cwsi=None if air_c is None else compute_cwsi(canopy_c, air_c, rh))
        for image, path in files.items():
            outbox.add(path, {**meta, "image": image})

    state["last_capture_ts"] = now
    if angle is not None:
        state["last_angle"] = angle
    return True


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
    from pivoteye.node import hardware as hw
    if unit.kind == "smart":
        return {"camera": hw.PiCamera(0), "nir_camera": hw.PiCamera(1), "thermal": hw.Lepton(),
                "air": hw.SHT45(), "angle": hw.GpsAngle(cfg.center_lat, cfg.center_lon)}
    return {"camera": hw.PiCamera(0), "angle": hw.HubAngle(cfg.hub_url)}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--unit", required=True)
    ap.add_argument("--outbox", default="/var/lib/pivoteye/outbox")
    ap.add_argument("--max-gb", type=float, default=8.0)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)

    cfg = load_config(args.config)
    unit = next((u for u in cfg.units if u.unit_id == args.unit), None)
    if unit is None:
        known = ", ".join(u.unit_id for u in cfg.units)
        raise SystemExit(f"unknown unit {args.unit!r}; known units: {known}")
    try:
        devices = build_devices(unit, cfg)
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
