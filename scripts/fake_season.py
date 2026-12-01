"""Build a simulated field for trying the dashboard without hardware.

    python scripts/fake_season.py --config farm.example.yaml --db data/hub.db --data data

One pass of synthetic captures covers the whole field. Like the real system,
water stress (CWSI), vigour (NDVI) and canopy cover exist only on the rings of
the 3 smart units; every ring has colour photos with disease/pest scores. There
is a late-blight patch (about 3x3 cells, on cheap-camera rings) and a dry ring
(high CWSI on the middle smart unit's ring), plus 8 days of hourly weather, a
soil reading and a week of trap counts.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from datetime import datetime, timedelta, UTC
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pivoteye.config import FarmConfig, load_config  # noqa: E402
from pivoteye.geo import sectors_in_ring  # noqa: E402
from pivoteye.hub import db  # noqa: E402
from pivoteye.hub.grid import aggregate_pass  # noqa: E402

PATCH_BEARING, PATCH_RADIUS_M = 120.0, 310.0     # blight patch centre


def _placeholder(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = np.full((48, 64, 3), (60, 140, 70), np.uint8)
    cv2.imwrite(str(path), img)


def build_season(cfg: FarmConfig, db_path: Path, data_dir: Path, seed: int = 7) -> dict:
    rng = random.Random(seed)
    db_path, data_dir = Path(db_path), Path(data_dir)
    db.init_db(db_path)
    img_path = data_dir / "photos" / "fake" / "placeholder.jpg"
    _placeholder(img_path)
    now = datetime.now(UTC)
    con = db.connect(db_path)
    try:
        con.execute("INSERT OR REPLACE INTO passes VALUES(1,?,?,?,?,?)",
                    (db.iso(now - timedelta(hours=2)), 0.0, 360.0, 359.0, db.iso(now)))
        rings = int(cfg.pivot_length_m // cfg.cell_m)
        smart = sorted((u for u in cfg.units if u.kind == "smart"), key=lambda u: u.radius_m)
        cheap = [u for u in cfg.units if u.kind == "cheap"] or smart
        smart_ring = {int(u.radius_m // cfg.cell_m): u.unit_id for u in smart}
        dry_ring = int(smart[len(smart) // 2].radius_m // cfg.cell_m) if smart else -1
        n = patch = dry = 0
        for ring in range(rings):
            count = sectors_in_ring(ring)
            radius = (ring + 0.5) * cfg.cell_m
            if ring in smart_ring:
                unit, kind = smart_ring[ring], "smart"
            else:
                unit = min(cheap, key=lambda u: abs(u.radius_m - radius)).unit_id
                kind = "cheap"
            for sector in range(count):
                angle = (sector + 0.5) / count * 360.0
                d_ang = abs((angle - PATCH_BEARING + 180) % 360 - 180)
                in_patch = (abs(radius - PATCH_RADIUS_M) <= 1.5 * cfg.cell_m
                            and math.radians(d_ang) * radius <= 1.5 * cfg.cell_m)
                in_dry = ring == dry_ring
                patch += in_patch
                dry += in_dry
                meta = {
                    "unit_id": unit, "kind": kind, "capture_id": f"fake-{n}",
                    "image": "color", "ts": db.iso(now),
                    "disease_score": (0.9 if in_patch else 0.04) + rng.uniform(0, 0.02),
                    "pest_score": rng.uniform(0, 0.02), "flowers": 0, "processed": True,
                }
                if kind == "smart":
                    meta.update(cwsi=(0.9 if in_dry else 0.3) + rng.uniform(-0.03, 0.03),
                                ndvi_mean=0.72 + rng.uniform(-0.03, 0.03),
                                canopy_cover_pct=65.0 + rng.uniform(-3, 3))
                if in_patch:
                    meta["detections"] = [{"label": "late_blight", "score": 0.9,
                                           "box": [4, 4, 30, 30], "suspected": True,
                                           "crop": None}]
                con.execute(
                    "INSERT INTO photos(id,unit_id,kind,ts,angle,radius_m,pass_id,path,meta_json,"
                    "image,processed) VALUES(?,?,?,?,?,?,?,?,?,'color',1)",
                    (f"fake-{n}-color", unit, kind, db.iso(now), angle, radius, 1,
                     str(img_path), json.dumps(meta)))
                n += 1
        # hourly weather, last 8 days: hot dry days, humid nights
        for h in range(8 * 24, -1, -1):
            ts = now - timedelta(hours=h)
            hour = (ts.hour + 2) % 24                       # local hour
            diurnal = math.sin((hour - 9) / 24 * 2 * math.pi)
            sun = max(0.0, math.sin((hour - 6) / 12 * math.pi)) if 6 <= hour <= 18 else 0.0
            con.execute("INSERT INTO weather VALUES(?,?,?,?,?,?)",
                        (db.iso(ts), 22 + 8 * diurnal, 62 - 25 * diurnal, 2.5, 850 * sun, 0.0))
        con.execute("INSERT INTO soil VALUES(?,?,?)", (db.iso(now - timedelta(hours=1)), "probe-1", 15.0))
        for d in range(7, -1, -1):
            for unit in (u.unit_id for u in cfg.units if u.kind == "trap"):
                con.execute("INSERT INTO trap_counts VALUES(?,?,?)",
                            (db.iso(now - timedelta(days=d, hours=1)), unit, rng.randint(2, 12)))
        con.commit()
        aggregate_pass(con, 1, cfg.cell_m)
    finally:
        con.close()
    return {"photos": n, "patch_cells": patch, "dry_ring_cells": dry}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--data", required=True)
    a = ap.parse_args()
    info = build_season(load_config(a.config), Path(a.db), Path(a.data))
    print(f"fake season written to {a.db}: {info}")


if __name__ == "__main__":
    main()
