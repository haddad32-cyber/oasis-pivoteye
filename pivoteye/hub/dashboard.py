"""Grower dashboard: JSON APIs plus a single offline Arabic/English page."""
from __future__ import annotations

import json
import math
import shutil
import statistics
import time
import sqlite3
from datetime import date, datetime, timedelta, UTC
from pathlib import Path

import cv2
from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape

from pivoteye.config import FarmConfig
from pivoteye.geo import angle_delta, cell_of, polar_to_latlon, sectors_in_ring
from pivoteye.hub import db
from pivoteye.hub.blight import blight_risk, day_weather_from_daily
from pivoteye.hub.growth import growth_stage
from pivoteye.hub.hotspots import find_hotspots
from pivoteye.hub.stages import Stage
from pivoteye.hub.i18n import STRINGS, norm_lang, t
from pivoteye.hub.water import et0_fao56, irrigation_advice, kc_potato
from pivoteye.hub.weather_daily import daily_weather

HERE = Path(__file__).parent
UTC_OFFSET_H = 2.0                      # Egypt, fixed offset like daily_weather's default
CELL_METRICS = ("cwsi", "ndvi", "disease_score", "pest_score")
LAYERS = CELL_METRICS + ("canopy", "water_need")
# (metric, higher_is_worse)
HOTSPOT_METRICS = (("cwsi", True), ("ndvi", False), ("disease_score", True),
                   ("pest_score", True))
DETECTION_METRICS = ("disease_score", "pest_score")
MIN_DETECTION_SCORE = 0.5   # weaker detections are ignored for hot spots (map shows raw)
_IMAGE_EXTS = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
_ARC_STEPS = 3
CANOPY_TTL_S = 60.0
DISK_LOW_PCT = 10.0
THUMB_PX = 480
_COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def estimate_stage(days: int) -> Stage:
    """Stage from days since planting alone (used when no recent canopy photos exist)."""
    for limit, stage in ((20, Stage.PRE_EMERGENCE), (35, Stage.EMERGENCE),
                         (60, Stage.CANOPY_DEVELOPMENT), (100, Stage.TUBER_BULKING)):
        if days <= limit:
            return stage
    return Stage.SENESCENCE


def _meta(raw) -> dict:
    try:
        m = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return m if isinstance(m, dict) else {}


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) \
        and math.isfinite(v) else None


def _cell_geometry(cfg: FarmConfig, ring: int, sector: int) -> dict:
    n = sectors_in_ring(ring)
    a0, a1 = sector / n * 360.0, (sector + 1) / n * 360.0
    r0, r1 = ring * cfg.cell_m, (ring + 1) * cfg.cell_m
    return {"ring": ring, "sector": sector, "a0": a0, "a1": a1, "r0": r0, "r1": r1}


def _polygon(cfg: FarmConfig, g: dict) -> list[list[float]]:
    pts = []
    for i in range(_ARC_STEPS + 1):                       # outer edge, a0 -> a1
        a = g["a0"] + (g["a1"] - g["a0"]) * i / _ARC_STEPS
        pts.append(polar_to_latlon(cfg.center_lat, cfg.center_lon, a, g["r1"]))
    for i in range(_ARC_STEPS + 1):                       # inner edge, a1 -> a0
        a = g["a1"] - (g["a1"] - g["a0"]) * i / _ARC_STEPS
        pts.append(polar_to_latlon(cfg.center_lat, cfg.center_lon, a, g["r0"]))
    pts.append(pts[0])
    return [[lon, lat] for lat, lon in pts]               # GeoJSON order


def _thumbnail(path: Path) -> bytes | None:
    """JPEG no larger than THUMB_PX on its long side, or None if unreadable."""
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        return None
    h, w = img.shape[:2]
    scale = THUMB_PX / max(h, w)
    if scale < 1:
        img = cv2.resize(img, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return buf.tobytes() if ok else None


def _compass(angle: float, lang: str) -> str:
    return t("dir_" + _COMPASS[round(angle / 45.0) % 8], lang)


def _directions(cfg: FarmConfig, cells: list[tuple[int, int]],
                lang: str) -> tuple[str, float, float | None]:
    """(text, mean radius m, mean bearing deg or None) for a group of cells.

    The bearing is omitted when the cells span more than 180 degrees (a ring)."""
    radius = sum((r + 0.5) * cfg.cell_m for r, _ in cells) / len(cells)
    sx = sy = 0.0
    for r, s in cells:
        a = math.radians((s + 0.5) / sectors_in_ring(r) * 360.0)
        sx, sy = sx + math.sin(a), sy + math.cos(a)
    bearing = math.degrees(math.atan2(sx, sy)) % 360.0
    spread = max(abs(angle_delta(bearing, (s + 0.5) / sectors_in_ring(r) * 360.0))
                 for r, s in cells)
    if spread > 90.0:                     # cells wrap more than 180 degrees around
        bearing = None
    compass = t("bearing", lang, dir=_compass(bearing, lang)) if bearing is not None else ""
    if not cfg.tower_radii_m:
        return compass, radius, bearing
    idx = min(range(len(cfg.tower_radii_m)), key=lambda i: abs(cfg.tower_radii_m[i] - radius))
    offset = radius - cfg.tower_radii_m[idx]
    tower = t("tower", lang, n=idx + 1)
    m = int(round(abs(offset) / 5.0)) * 5
    if m == 0:
        where = t("near_tower", lang, tower=tower)
    else:
        where = t("toward_end" if offset > 0 else "toward_center", lang, tower=tower, m=m)
    return (f"{where} ({compass})" if compass else where), radius, bearing


def register_dashboard(app: FastAPI, cfg: FarmConfig, db_path: Path, data_dir: Path) -> None:
    db_path, data_dir = Path(db_path), Path(data_dir)
    env = Environment(loader=FileSystemLoader(HERE / "templates"),
                      autoescape=select_autoescape(["html"]))
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    def connect() -> sqlite3.Connection:
        return db.connect(db_path)

    def pick_pass(con, pass_id: int | None) -> int | None:
        if pass_id is not None:
            return pass_id
        row = con.execute("SELECT MAX(pass_id) FROM cells").fetchone()
        return row[0]

    def load_cells(con, pass_id: int, metric: str) -> dict[tuple[int, int], float]:
        rows = con.execute("SELECT ring,sector,value FROM cells WHERE pass_id=? AND metric=?",
                           (pass_id, metric)).fetchall()
        return {(r["ring"], r["sector"]): r["value"] for r in rows}

    def hotspot_cells(con, pass_id: int, metric: str) -> dict[tuple[int, int], float]:
        cells = load_cells(con, pass_id, metric)
        if metric in DETECTION_METRICS:
            cells = {c: (v if v >= MIN_DETECTION_SCORE else 0.0) for c, v in cells.items()}
        return cells

    def pass_photos(con, pass_id: int):
        """Unique captures of a pass: (id, ring, sector, meta), color/primary image only."""
        seen, out = set(), []
        rows = con.execute(
            "SELECT id,angle,radius_m,meta_json FROM photos WHERE pass_id=?"
            " AND angle IS NOT NULL AND radius_m IS NOT NULL ORDER BY ts, id", (pass_id,))
        for r in rows.fetchall():
            m = _meta(r["meta_json"])
            if m.get("image") not in (None, "color"):
                continue
            key = str(m.get("capture_id") or r["id"])
            if key in seen:
                continue
            seen.add(key)
            ring, sector = cell_of(r["angle"], r["radius_m"], cfg.cell_m)
            out.append((r["id"], ring, sector, m))
        return out

    # ---- page -----------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    def index(lang: str | None = None):
        lang = norm_lang(lang)
        strings = STRINGS[lang]
        return env.get_template("index.html").render(
            lang=lang, dir="rtl" if lang == "ar" else "ltr", t=lambda k, **kw: t(k, lang, **kw),
            other_lang="en" if lang == "ar" else "ar", strings=strings,
            pivot_length_m=cfg.pivot_length_m, tower_radii_m=cfg.tower_radii_m)

    # ---- layers ---------------------------------------------------------------
    @app.get("/api/layers/{metric}")
    def layer(metric: str, pass_id: int | None = None, lang: str | None = None):
        if metric not in LAYERS:
            raise HTTPException(404, "unknown layer")
        con = connect()
        try:
            pid = pick_pass(con, pass_id)
            values: dict[tuple[int, int], float] = {}
            message = None
            if pid is not None:
                if metric == "water_need":
                    w = compute_water(norm_lang(lang))
                    if not w["available"]:
                        message = w["reason"]
                    else:
                        cw = load_cells(con, pid, "cwsi")
                        med = statistics.median(cw.values()) if cw else 0.0
                        allc = con.execute("SELECT DISTINCT ring,sector FROM cells"
                                           " WHERE pass_id=?", (pid,)).fetchall()
                        for r in allc:
                            c = (r["ring"], r["sector"])
                            f = min(1.5, max(0.5, 1 + (cw[c] - med))) if c in cw else 1.0
                            values[c] = round(w["mm"] * f, 1)
                elif metric == "canopy":
                    acc: dict[tuple[int, int], list[float]] = {}
                    for _, ring, sector, m in pass_photos(con, pid):
                        v = _num(m.get("canopy_cover_pct"))
                        if v is not None:
                            acc.setdefault((ring, sector), []).append(v)
                    values = {c: sum(v) / len(v) for c, v in acc.items()}
                else:
                    values = load_cells(con, pid, metric)
        finally:
            con.close()
        feats = []
        for (ring, sector), value in sorted(values.items()):
            g = _cell_geometry(cfg, ring, sector)
            feats.append({"type": "Feature",
                          "geometry": {"type": "Polygon", "coordinates": [_polygon(cfg, g)]},
                          "properties": {**g, "value": value}})
        return {"type": "FeatureCollection", "features": feats, "metric": metric,
                "pass_id": pid, "message": message, "pivot_length_m": cfg.pivot_length_m,
                "tower_radii_m": cfg.tower_radii_m}

    # ---- hot spots ------------------------------------------------------------
    @app.get("/api/hotspots")
    def hotspots(pass_id: int | None = None, lang: str | None = None):
        lang = norm_lang(lang)
        con = connect()
        try:
            pid = pick_pass(con, pass_id)
            if pid is None:
                return {"pass_id": None, "hotspots": []}
            prev_row = con.execute("SELECT MAX(pass_id) FROM cells WHERE pass_id<?",
                                   (pid,)).fetchone()
            prev_id = prev_row[0]
            found = []
            for metric, worse_high in HOTSPOT_METRICS:
                cur = hotspot_cells(con, pid, metric)
                prev = hotspot_cells(con, prev_id, metric) if prev_id is not None else None
                found += find_hotspots(cur, prev or None, worse_high, metric=metric)
            found.sort(key=lambda h: h.severity, reverse=True)
            photos = pass_photos(con, pid) if found else []
        finally:
            con.close()

        out = []
        for h in found:
            cellset = set(h.cells)
            mine = [(pid_, m) for pid_, ring, sector, m in photos if (ring, sector) in cellset]
            dets = [d for _, m in mine for d in (m.get("detections") or []) if isinstance(d, dict)]
            wants_dets = h.metric in ("disease_score", "pest_score")
            ranked = sorted(mine, key=lambda p: -(len(p[1].get("detections") or [])
                                                    if wants_dets else 0))
            relevant = dets if wants_dets else []
            if relevant:
                suspected = any(bool(d.get("suspected")) for d in relevant)
            else:
                suspected = h.metric == "disease_score" and not cfg.disease_model_is_field_trained
            text, radius, bearing = _directions(cfg, h.cells, lang)
            labels = sorted({str(d.get("label")) for d in relevant if d.get("label")})
            out.append({
                "metric": h.metric, "metric_label": t("metric_" + h.metric, lang),
                "kind": h.kind, "kind_label": t("kind_" + h.kind, lang),
                "trend": h.trend, "trend_label": t("trend_" + h.trend, lang),
                "severity": round(h.severity, 4), "directions": text,
                "radius_m": round(radius, 1), "bearing_deg": None if bearing is None else round(bearing, 1),
                "suspected": suspected,
                "suspected_label": t("suspected", lang) if suspected else None,
                "labels": labels,
                "photos": [f"/photos/{p}" for p, _ in ranked[:3]],
                "thumbs": [f"/photos/{p}?thumb=1" for p, _ in ranked[:3]],
                "cells": [_cell_geometry(cfg, r, s) for r, s in h.cells],
            })
        return {"pass_id": pid, "hotspots": out}

    # ---- photos ---------------------------------------------------------------
    @app.get("/photos/{photo_id}")
    def photo(photo_id: str, thumb: int = 0):
        con = connect()
        try:
            row = con.execute("SELECT path FROM photos WHERE id=?", (photo_id,)).fetchone()
        finally:
            con.close()
        if row is None:
            raise HTTPException(404, "no such photo")
        p = Path(row["path"])
        if not p.is_absolute() and not p.exists():
            p = data_dir / p
        try:
            p = p.resolve(strict=True)
            p.relative_to(data_dir.resolve())
        except (OSError, ValueError):
            raise HTTPException(404, "no such photo")
        media = _IMAGE_EXTS.get(p.suffix.lower())
        if media is None or not p.is_file():
            raise HTTPException(404, "no such photo")
        if thumb:
            small = _thumbnail(p)
            if small is not None:
                return Response(small, media_type="image/jpeg",
                                headers={"Cache-Control": "max-age=86400"})
        return FileResponse(p, media_type=media)

    # ---- water, blight, passes, traps ----------------------------------------
    def local_today() -> date:
        return (datetime.now(UTC) + timedelta(hours=UTC_OFFSET_H)).date()

    canopy_cache: dict = {"at": 0.0, "val": None}

    def canopy_means(con, now: datetime) -> tuple[float | None, float, bool]:
        """(cover % last 7 d, trend pts/week, flowers seen) from smart-unit color photos.

        Filtered and extracted in SQL, and cached for CANOPY_TTL_S seconds.
        """
        if canopy_cache["val"] is not None and time.monotonic() - canopy_cache["at"] < CANOPY_TTL_S:
            return canopy_cache["val"]
        rows = con.execute(
            "SELECT ts, json_extract(meta_json,'$.canopy_cover_pct') AS c,"
            " json_extract(meta_json,'$.flowers') AS f FROM photos"
            " WHERE kind='smart' AND ts>=? AND json_extract(meta_json,'$.image')='color'",
            (db.iso(now - timedelta(days=14)),)).fetchall()
        cut = db.iso(now - timedelta(days=7))
        cur, prev, flowers = [], [], False
        for r in rows:
            recent = r["ts"] >= cut
            c = _num(r["c"])
            if c is not None:
                (cur if recent else prev).append(c)
            if recent and (_num(r["f"]) or 0) > 0:
                flowers = True
        canopy = sum(cur) / len(cur) if cur else None
        trend = canopy - sum(prev) / len(prev) if cur and prev else 0.0
        canopy_cache.update(at=time.monotonic(), val=(canopy, trend, flowers))
        return canopy_cache["val"]

    def compute_water(lang: str) -> dict:
        now = datetime.now(UTC)
        today = local_today()
        yesterday = today - timedelta(days=1)
        con = connect()
        try:
            dw = daily_weather(con, yesterday, UTC_OFFSET_H)
            canopy, trend, flowers = canopy_means(con, now)
            soil_rows = con.execute(
                "SELECT probe_id, vwc_pct FROM soil WHERE ts>=? AND vwc_pct IS NOT NULL"
                " ORDER BY ts", (db.iso(now - timedelta(hours=24)),)).fetchall()
        finally:
            con.close()
        need = None if dw is None else (dw.tmax_c, dw.tmin_c, dw.rh_max, dw.rh_min,
                                        dw.u2_ms, dw.rs_mj)
        if need is None or any(v is None for v in need):
            return {"available": False, "reason": t("water_no_weather", lang)}
        latest = {r["probe_id"]: r["vwc_pct"] for r in soil_rows}   # last one per probe wins
        soil = sum(latest.values()) / len(latest) if latest else None
        days = (today - cfg.planting_date).days
        estimated = canopy is None
        stage = estimate_stage(days) if estimated else growth_stage(days, canopy, trend, flowers)
        et0 = et0_fao56(*need, cfg.elevation_m, cfg.center_lat, yesterday.timetuple().tm_yday)
        kc = kc_potato(stage)
        adv = irrigation_advice(et0, kc, soil, mm_at_100pct=cfg.mm_at_100pct,
                                rotation_hours_at_100pct=cfg.rotation_hours_at_100pct,
                                lang=lang)
        reason = adv.reason + (" — " + t("stage_estimated", lang) if estimated else "")
        return {"available": True, "mm": adv.mm, "pivot_percent": adv.pivot_percent,
                "run_hours": adv.run_hours,
                "reason": reason, "et0": round(et0, 2), "kc": kc,
                "stage": stage.value, "stage_label": t("stage_" + stage.value, lang),
                "stage_estimated": estimated, "soil_vwc_pct": soil,
                "day": yesterday.isoformat()}

    @app.get("/api/water/today")
    def water_today(lang: str | None = None):
        return compute_water(norm_lang(lang))

    @app.get("/api/blight")
    def blight(lang: str | None = None):
        lang = norm_lang(lang)
        today = local_today()
        con = connect()
        try:
            daily = [daily_weather(con, today - timedelta(days=i), UTC_OFFSET_H)
                     for i in range(6, -1, -1)]
        finally:
            con.close()
        days = [d for d in (day_weather_from_daily(x) for x in daily if x is not None)
                if d is not None]
        risk = blight_risk(days) if days else "unknown"
        return {"risk": risk, "label": t("risk_" + risk, lang),
                "days": [{"day": d.day.isoformat(), "min_temp_c": d.min_temp_c,
                          "hours_rh90": d.hours_rh90} for d in days]}

    @app.get("/api/passes")
    def passes():
        con = connect()
        try:
            rows = con.execute(
                "SELECT pass_id,start_ts,last_ts,"
                " EXISTS(SELECT 1 FROM cells c WHERE c.pass_id=p.pass_id) AS has_cells"
                " FROM passes p ORDER BY pass_id").fetchall()
        finally:
            con.close()
        return [{"pass_id": r["pass_id"], "start_ts": r["start_ts"], "last_ts": r["last_ts"],
                 "has_cells": bool(r["has_cells"])} for r in rows]

    @app.get("/api/health")
    def health(lang: str | None = None):
        lang = norm_lang(lang)
        du = shutil.disk_usage(data_dir)
        pct = round(100.0 * du.free / du.total, 1) if du.total else 0.0
        con = connect()
        try:
            last = {r["unit_id"]: r["ts"] for r in con.execute(
                "SELECT unit_id, MAX(ts) AS ts FROM photos GROUP BY unit_id")}
            backlog = con.execute(
                f"SELECT COUNT(*) FROM photos WHERE {db.UNPROCESSED_WHERE}").fetchone()[0]
            w = con.execute("SELECT MAX(ts) FROM weather").fetchone()[0]
        finally:
            con.close()
        low = pct < DISK_LOW_PCT
        return {"disk_free_bytes": du.free, "disk_free_pct": pct, "disk_low": low,
                "warning": t("health_disk_low", lang, pct=f"{pct}") if low else None,
                "last_photo": last, "backlog": backlog, "last_weather_ts": w}

    @app.get("/api/traps")
    def traps():
        """Per trap per local day the MAX count (each photo sees the whole card, so
        counts accumulate until the card is replaced). new_today = today's max minus
        yesterday's, or today's max if the count dropped (card replaced)."""
        today = local_today()
        days = [today - timedelta(days=i) for i in range(13, -1, -1)]
        units = {u.unit_id: [0] * 14 for u in cfg.units if u.kind == "trap"}
        index = {d: i for i, d in enumerate(days)}
        since = datetime.combine(days[0], datetime.min.time(), UTC) - timedelta(hours=UTC_OFFSET_H)
        con = connect()
        try:
            rows = con.execute("SELECT ts,unit_id,count FROM trap_counts WHERE ts>=?",
                               (db.iso(since),)).fetchall()
        finally:
            con.close()
        for r in rows:
            d = (db.parse_ts(r["ts"]) + timedelta(hours=UTC_OFFSET_H)).date()
            if r["unit_id"] in units and d in index and r["count"] is not None:
                series = units[r["unit_id"]]
                series[index[d]] = max(series[index[d]], r["count"])
        new_today = {}
        for unit, series in units.items():
            cur, prev = series[-1], series[-2]
            new_today[unit] = cur - prev if cur >= prev else cur
        return {"days": [d.isoformat() for d in days], "units": units, "new_today": new_today}
