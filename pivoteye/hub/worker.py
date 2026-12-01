"""Background worker: run detectors on new photos and refresh grid cells."""
from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

import cv2

from pivoteye.config import FarmConfig
from pivoteye.hub.disease import (DISEASE_LABELS, FLOWER_LABEL, PEST_PREFIX, Detector,
                                  save_crop)
from pivoteye.hub import db as hubdb
from pivoteye.hub.grid import aggregate_pass
from pivoteye.hub.traps import count_insects

log = logging.getLogger(__name__)
BATCH = 200   # photos per worker cycle; the map refreshes after every batch


def _meta(raw) -> dict:
    try:
        m = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return m if isinstance(m, dict) else {}


def _load(row, data_dir: Path):
    p = Path(row["path"])
    if not p.is_absolute() and not p.exists():
        p = data_dir / p
    return cv2.imread(str(p)) if p.exists() else None


def _write_meta(con: sqlite3.Connection, metas: dict[str, dict], ids) -> None:
    for pid in ids:
        m = metas[pid]
        con.execute("UPDATE photos SET meta_json=?, processed=? WHERE id=?",
                    (json.dumps(m), 1 if m.get("processed") else 0, pid))
    con.commit()


def process_new(con: sqlite3.Connection, detector: Detector, cfg: FarmConfig,
                data_dir) -> int:
    """Process up to BATCH unprocessed color photos and trap photos (oldest first);
    returns photos processed. Sibling rows of the same capture (nir, thermal) share
    unit_id and ts, so they are fetched through the (unit_id, ts) index."""
    data_dir = Path(data_dir)
    touched: set[int] = set()
    rows = con.execute(f"SELECT * FROM photos WHERE {hubdb.UNPROCESSED_WHERE}"
                       " ORDER BY ts, id LIMIT ?", (BATCH,)).fetchall()
    metas = {r["id"]: _meta(r["meta_json"]) for r in rows}
    by_capture: dict[str, list[str]] = {}
    for r in rows:
        cap = metas[r["id"]].get("capture_id")
        if not cap or r["kind"] == "trap":
            continue
        for sib in con.execute("SELECT id, meta_json FROM photos WHERE unit_id=? AND ts=?",
                               (r["unit_id"], r["ts"])).fetchall():
            m = metas.setdefault(sib["id"], _meta(sib["meta_json"]))
            if str(m.get("capture_id")) == str(cap):
                by_capture.setdefault(str(cap), [])
                if sib["id"] not in by_capture[str(cap)]:
                    by_capture[str(cap)].append(sib["id"])

    try:
        done = _process_rows(con, detector, cfg, data_dir, rows, metas, by_capture, touched)
    finally:
        for pass_id in sorted(touched):
            try:
                aggregate_pass(con, pass_id, cfg.cell_m)
            except Exception:
                log.exception("aggregate_pass failed for pass %s", pass_id)
    return done


def _process_rows(con, detector, cfg, data_dir, rows, metas, by_capture, touched) -> int:
    done = 0
    for r in rows:
        meta = metas[r["id"]]
        if meta.get("processed"):          # e.g. written by an older hub: sync the column
            con.execute("UPDATE photos SET processed=1 WHERE id=?", (r["id"],))
            con.commit()
            continue
        is_trap = r["kind"] == "trap"
        if is_trap:
            if meta.get("image") not in (None, "color"):
                continue
        elif meta.get("image") != "color":
            continue

        img = _load(r, data_dir)
        if img is None:
            log.warning("photo %s: image missing or unreadable (%s)", r["id"], r["path"])
            meta["processed"] = True
            meta["error"] = "image missing or unreadable"
            _write_meta(con, metas, [r["id"]])
            done += 1
            continue

        if is_trap:
            count = count_insects(img)
            con.execute("INSERT INTO trap_counts(ts,unit_id,count) VALUES(?,?,?)",
                        (r["ts"], r["unit_id"], count))
            meta["processed"] = True
            meta["insect_count"] = count
            _write_meta(con, metas, [r["id"]])
            done += 1
            continue

        try:
            found = detector.detect(img)
        except Exception as exc:  # one bad photo must not abort the batch
            log.exception("photo %s: detector failed", r["id"])
            meta["processed"] = True
            meta["error"] = f"detector failed: {exc}"
            _write_meta(con, metas, [r["id"]])
            done += 1
            continue

        suspected = not cfg.disease_model_is_field_trained
        disease = pest = 0.0
        flowers = 0
        dets = []
        for d in found:
            if d.label in DISEASE_LABELS:
                disease = max(disease, float(d.score))
            elif d.label.startswith(PEST_PREFIX):
                pest = max(pest, float(d.score))
            elif d.label == FLOWER_LABEL:
                flowers += 1
                continue
            else:
                continue
            crop = data_dir / "crops" / r["id"] / f"{len(dets)}_{d.label}.jpg"
            ok = save_crop(img, d, crop)
            dets.append({"label": d.label, "score": float(d.score),
                         "box": [int(v) for v in d.box], "suspected": suspected,
                         "crop": crop.relative_to(data_dir).as_posix() if ok else None})
        cap = meta.get("capture_id")
        ids = by_capture.get(str(cap), [r["id"]]) if cap else [r["id"]]
        for pid in ids:
            metas[pid].update(disease_score=disease, pest_score=pest, flowers=flowers,
                              processed=True)
        meta["detections"] = dets
        _write_meta(con, metas, ids)
        done += 1
        if r["pass_id"] is not None:
            touched.add(r["pass_id"])

    return done
