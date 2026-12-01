"""Aggregate per-photo numbers into polar grid cells for one pivot pass."""
from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from pathlib import Path

from pivoteye.geo import cell_of
from pivoteye.hub import db as hubdb

# meta_json key -> name stored in cells.metric
METRICS = {
    "cwsi": "cwsi",
    "ndvi_mean": "ndvi",
    "disease_score": "disease_score",
    "pest_score": "pest_score",
}


def aggregate_pass(db: sqlite3.Connection | Path | str, pass_id: int, cell_m: float) -> None:
    """Write the mean of each metric per (ring, sector) cell for a pass.

    Each capture yields up to 3 photo rows with identical numbers, so photos are
    deduplicated by meta capture_id. Photos without angle or radius are skipped.
    Existing cells for the pass are replaced, so re-running is idempotent.
    """
    own = not isinstance(db, sqlite3.Connection)
    con = hubdb.connect(Path(db)) if own else db
    try:
        sums: dict[tuple[int, int, str], list[float]] = defaultdict(list)
        seen: set[str] = set()
        photos = con.execute(
            "SELECT id, angle, radius_m, meta_json FROM photos WHERE pass_id=?"
            " AND angle IS NOT NULL AND radius_m IS NOT NULL ORDER BY ts, id", (pass_id,))
        for row in photos.fetchall():
            try:
                meta = json.loads(row[3])
            except (TypeError, ValueError):
                continue
            if not isinstance(meta, dict):
                continue
            key = str(meta.get("capture_id") or row[0])
            if key in seen:
                continue
            seen.add(key)
            ring, sector = cell_of(row[1], row[2], cell_m)
            for mkey, name in METRICS.items():
                v = meta.get(mkey)
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                    sums[(ring, sector, name)].append(float(v))
        with con:
            con.execute("DELETE FROM cells WHERE pass_id=?", (pass_id,))
            con.executemany(
                "INSERT INTO cells(pass_id,ring,sector,metric,value) VALUES(?,?,?,?,?)",
                [(pass_id, r, s, m, sum(v) / len(v)) for (r, s, m), v in sums.items()])
    finally:
        if own:
            con.close()
