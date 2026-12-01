"""Hub HTTP API: photo upload, angle, weather and soil ingest."""
from __future__ import annotations

import json
import logging
import math
import os
import re
import sqlite3
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, UTC
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from pivoteye.config import FarmConfig, end_tower_id, load_config
from pivoteye.geo import angle_delta
from pivoteye.hub import db
from pivoteye.hub.dashboard import register_dashboard
from pivoteye.hub.passes import PassState, assign_pass

_SAFE = re.compile(r"[^A-Za-z0-9._-]")
_REQUIRED = ("unit_id", "kind", "ts", "capture_id", "image")
_IMAGES = ("color", "nir", "thermal")
_KINDS = ("smart", "cheap", "trap")
_IMAGE_EXTS = (".jpg", ".jpeg", ".png")
_MAX_ID = 128
WORKER_INTERVAL_S = 60.0
INTERP_WINDOW = timedelta(minutes=10)
log = logging.getLogger(__name__)


class NullDetector:
    """Used when no ONNX model is installed: finds nothing."""

    def detect(self, img):
        return []


def make_detector(cfg: FarmConfig, data_dir: Path):
    """OnnxDetector if <data_dir>/../models/disease.onnx (or $PIVOTEYE_MODEL) and its
    labels.txt exist and load, else NullDetector."""
    model = Path(os.environ.get("PIVOTEYE_MODEL") or Path(data_dir).parent / "models" / "disease.onnx")
    labels = model.with_name("labels.txt")
    if model.is_file() and labels.is_file():
        try:
            from pivoteye.hub.disease import OnnxDetector
            names = [x.strip() for x in labels.read_text(encoding="utf-8").splitlines() if x.strip()]
            return OnnxDetector(model, names, suspected=not cfg.disease_model_is_field_trained)
        except Exception:
            log.exception("could not load disease model %s; running without it", model)
    return NullDetector()


def _worker_loop(cfg: FarmConfig, db_path: Path, data_dir: Path, stop: threading.Event,
                 interval: float) -> None:
    from pivoteye.hub.worker import process_new
    detector = make_detector(cfg, data_dir)
    while not stop.is_set():
        try:
            con = db.connect(db_path)
            try:
                process_new(con, detector, cfg, data_dir)
            finally:
                con.close()
        except Exception:
            log.exception("background worker pass failed")
        stop.wait(interval)


def _end_tower_angle_at(con: sqlite3.Connection, end_tower: str, ts: datetime) -> float | None:
    """End-tower angle at ts, interpolated (shortest arc) between the nearest end-tower
    photos before and after ts, both within INTERP_WINDOW; None if either is missing."""
    t, lo, hi = db.iso(ts), db.iso(ts - INTERP_WINDOW), db.iso(ts + INTERP_WINDOW)
    q = ("SELECT ts, angle FROM photos WHERE unit_id=? AND angle IS NOT NULL"
         " AND ts BETWEEN ? AND ? ORDER BY ts {} LIMIT 1")
    before = con.execute(q.format("DESC"), (end_tower, lo, t)).fetchone()
    after = con.execute(q.format("ASC"), (end_tower, t, hi)).fetchone()
    if before is None or after is None:
        return None
    t0, t1 = db.parse_ts(before["ts"]), db.parse_ts(after["ts"])
    if t1 <= t0:
        return before["angle"]
    f = (ts - t0) / (t1 - t0)
    return (before["angle"] + f * angle_delta(before["angle"], after["angle"])) % 360.0


def _backfill_angles(con: sqlite3.Connection, end_tower: str, ts: datetime) -> None:
    """A new end-tower photo may close the bracket for photos that arrived earlier."""
    rows = con.execute(
        "SELECT id, ts FROM photos WHERE ts BETWEEN ? AND ? AND angle IS NULL"
        " AND unit_id<>? AND kind<>'trap'",
        (db.iso(ts - INTERP_WINDOW), db.iso(ts), end_tower)).fetchall()
    for r in rows:
        a = _end_tower_angle_at(con, end_tower, db.parse_ts(r["ts"]))
        if a is not None:
            con.execute("UPDATE photos SET angle=? WHERE id=?", (a, r["id"]))


def _float(v) -> float | None:
    try:
        f = float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None
    return f if f is not None and math.isfinite(f) else None


def _resolve_pass(con: sqlite3.Connection, is_end_tower: bool, angle, ts: datetime) -> int:
    latest = db.latest_pass(con)
    if is_end_tower and (latest is None or ts >= latest[0].last_ts):
        prev, start_ts = latest if latest else (None, ts)
        new = assign_pass(prev, angle, ts)
        if prev is None or new.pass_id != prev.pass_id:
            start_ts = ts
        db.save_pass(con, new, start_ts)
        return new.pass_id
    found = db.pass_at(con, ts)
    if found is not None:
        return found
    if latest is not None:  # photo predates every known pass: attach to the first
        return con.execute("SELECT MIN(pass_id) FROM passes").fetchone()[0]
    db.save_pass(con, PassState(1, None, 0.0, None, ts), ts)
    return 1


class SoilReading(BaseModel):
    probe_id: str
    vwc_pct: float
    ts: str | None = None


def create_app(cfg: FarmConfig, db_path: Path, data_dir: Path,
               start_worker: bool = False) -> FastAPI:
    db_path, data_dir = Path(db_path), Path(data_dir)
    db.init_db(db_path)
    data_dir.mkdir(parents=True, exist_ok=True)
    end_tower = end_tower_id(cfg)
    # Handlers are plain `def` (run in the threadpool); the lock serialises pass
    # bookkeeping within this process and BEGIN IMMEDIATE does so across processes.
    lock = threading.Lock()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        stop = threading.Event()
        thread = None
        if start_worker:
            thread = threading.Thread(
                target=_worker_loop, name="pivoteye-worker", daemon=True,
                args=(cfg, db_path, data_dir, stop, WORKER_INTERVAL_S))
            thread.start()
        try:
            yield
        finally:
            stop.set()
            if thread is not None:
                thread.join(timeout=5)

    app = FastAPI(title="PivotEye hub", lifespan=lifespan)

    @app.post("/api/upload", status_code=201)
    def upload(file: UploadFile = File(...), meta: str = Form(...)):
        try:
            m = json.loads(meta)
            if not isinstance(m, dict):
                raise ValueError("meta must be an object")
            missing = [k for k in _REQUIRED if m.get(k) in (None, "")]
            if missing:
                raise ValueError(f"missing {missing}")
            if m["image"] not in _IMAGES:
                raise ValueError(f"image must be one of {_IMAGES}")
            if m["kind"] not in _KINDS:
                raise ValueError(f"kind must be one of {_KINDS}")
            ts = db.parse_ts(str(m["ts"]))
            ts.strftime("%Y-%m-%d")
        except (ValueError, TypeError, AttributeError, OverflowError) as e:
            raise HTTPException(422, f"bad meta: {e}")
        photo_id = _SAFE.sub("_", f"{m['capture_id']}-{m['image']}")
        if len(photo_id) > _MAX_ID:
            raise HTTPException(422, "capture_id too long")
        content = file.file.read()
        if m["image"] == "thermal":
            ext = ".npy"
        else:
            ext = Path(file.filename or "").suffix.lower()
            ext = ext if ext in _IMAGE_EXTS else ".jpg"
        path = data_dir / "photos" / ts.strftime("%Y-%m-%d") / f"{photo_id}{ext}"
        angle = _float(m.get("angle"))
        with lock:
            con = db.connect(db_path)
            try:
                con.execute("BEGIN IMMEDIATE")
                if con.execute("SELECT 1 FROM photos WHERE id=?", (photo_id,)).fetchone():
                    return {"id": photo_id, "duplicate": True}
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
                is_end = end_tower is not None and m["unit_id"] == end_tower
                if end_tower is not None and not is_end and m["kind"] != "trap":
                    # units without GPS: trust the end tower's track over the node's
                    # (possibly stale) angle; keep the node's if no bracket exists yet
                    interp = _end_tower_angle_at(con, end_tower, ts)
                    if interp is not None:
                        angle = interp
                pass_id = _resolve_pass(con, is_end, angle, ts)
                con.execute(
                    "INSERT INTO photos(id,unit_id,kind,ts,angle,radius_m,pass_id,path,"
                    "meta_json,image,processed) VALUES(?,?,?,?,?,?,?,?,?,?,0)",
                    (photo_id, str(m["unit_id"]), str(m["kind"]), db.iso(ts), angle,
                     _float(m.get("radius_m")), pass_id, str(path), json.dumps(m), m["image"]))
                if is_end and angle is not None:
                    _backfill_angles(con, end_tower, ts)
                con.commit()
            finally:
                con.close()
        return {"id": photo_id, "pass_id": pass_id}

    @app.get("/api/angle")
    def angle():
        con = db.connect(db_path)
        try:
            row = con.execute(
                "SELECT angle, ts FROM photos WHERE unit_id=? AND angle IS NOT NULL"
                " ORDER BY ts DESC LIMIT 1", (end_tower,)).fetchone()
        finally:
            con.close()
        return {"angle": row["angle"], "ts": row["ts"]} if row else {"angle": None, "ts": None}

    @app.post("/api/weather", response_class=PlainTextResponse)
    async def weather(request: Request):
        form = await request.form()
        raw = str(form.get("dateutc") or "")
        try:
            ts = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
        except ValueError:
            ts = datetime.now(UTC)
        tempf, humidity = _float(form.get("tempf")), _float(form.get("humidity"))
        wind, solar = _float(form.get("windspeedmph")), _float(form.get("solarradiation"))
        rain = _float(form.get("rainratein"))
        if rain is None:
            rain = _float(form.get("hourlyrainin"))
        con = db.connect(db_path)
        try:
            con.execute(
                "INSERT INTO weather(ts,temp_c,rh,wind_ms,solar_wm2,rain_mm) VALUES(?,?,?,?,?,?)",
                (db.iso(ts),
                 None if tempf is None else (tempf - 32) * 5 / 9,
                 humidity,
                 None if wind is None else wind * 0.44704,
                 solar,
                 None if rain is None else rain * 25.4))
            # Ecowitt WH51 soil probes report through the same gateway upload.
            for n in range(1, 9):
                vwc = _float(form.get(f"soilmoisture{n}"))
                if vwc is not None:
                    con.execute("INSERT INTO soil(ts,probe_id,vwc_pct) VALUES(?,?,?)",
                                (db.iso(ts), f"wh51-{n}", vwc))
            con.commit()
        finally:
            con.close()
        return "OK"

    @app.post("/api/soil", status_code=201)
    def soil(r: SoilReading):
        try:
            ts = db.parse_ts(r.ts) if r.ts else datetime.now(UTC)
        except ValueError:
            raise HTTPException(422, "bad ts")
        con = db.connect(db_path)
        try:
            con.execute("INSERT INTO soil(ts,probe_id,vwc_pct) VALUES(?,?,?)",
                        (db.iso(ts), r.probe_id, r.vwc_pct))
            con.commit()
        finally:
            con.close()
        return {"ok": True}

    register_dashboard(app, cfg, db_path, data_dir)
    return app


def app_from_env() -> FastAPI:
    """Build the hub from PIVOTEYE_CONFIG / PIVOTEYE_DB / PIVOTEYE_DATA (systemd service)."""
    cfg_path = os.environ.get("PIVOTEYE_CONFIG", "farm.yaml")
    if not Path(cfg_path).is_file():
        raise RuntimeError(
            f"PivotEye hub: farm config not found at {cfg_path!r}; set PIVOTEYE_CONFIG to "
            "the farm.yaml path (see docs/INSTALL.md)")
    return create_app(load_config(cfg_path),
                      Path(os.environ.get("PIVOTEYE_DB", "data/hub.db")),
                      Path(os.environ.get("PIVOTEYE_DATA", "data")),
                      start_worker=True)


_ENV_APP: FastAPI | None = None


def __getattr__(name: str):
    """`pivoteye.hub.app:app` is built on first access, so importing this module (tests,
    tools) needs no config, while the service fails loudly if the config is missing."""
    global _ENV_APP
    if name == "app":
        if _ENV_APP is None:
            _ENV_APP = app_from_env()
        return _ENV_APP
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
