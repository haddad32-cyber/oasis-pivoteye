"""SQLite schema and small helpers for the hub."""
from __future__ import annotations

import sqlite3
from datetime import datetime, UTC
from pathlib import Path

from pivoteye.hub.passes import PassState

SCHEMA = """
CREATE TABLE IF NOT EXISTS photos(
  id TEXT PRIMARY KEY, unit_id TEXT NOT NULL, kind TEXT NOT NULL, ts TEXT NOT NULL,
  angle REAL, radius_m REAL, pass_id INTEGER, path TEXT NOT NULL, meta_json TEXT NOT NULL,
  image TEXT, processed INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS photos_unit_ts ON photos(unit_id, ts);
CREATE TABLE IF NOT EXISTS passes(
  pass_id INTEGER PRIMARY KEY, start_ts TEXT NOT NULL, start_angle REAL,
  travelled_deg REAL NOT NULL, last_angle REAL, last_ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS weather(
  ts TEXT NOT NULL, temp_c REAL, rh REAL, wind_ms REAL, solar_wm2 REAL, rain_mm REAL);
CREATE TABLE IF NOT EXISTS cells(
  pass_id INTEGER, ring INTEGER, sector INTEGER, metric TEXT, value REAL);
CREATE TABLE IF NOT EXISTS soil(ts TEXT NOT NULL, probe_id TEXT NOT NULL, vwc_pct REAL);
CREATE TABLE IF NOT EXISTS trap_counts(ts TEXT, unit_id TEXT, count INTEGER);
"""


# Photos the worker still has to look at: colour photos (and trap photos without an
# image tag). `image` may be NULL on rows written without it, so fall back to meta.
_IMAGE = "COALESCE(image, json_extract(meta_json,'$.image'))"
UNPROCESSED_WHERE = (f"processed=0 AND ({_IMAGE}='color' OR (kind='trap' AND {_IMAGE} IS NULL))")


def _migrate(con: sqlite3.Connection) -> None:
    """Add the image/processed columns to an older photos table and backfill them."""
    cols = {r[1] for r in con.execute("PRAGMA table_info(photos)")}
    if "image" not in cols:
        con.execute("ALTER TABLE photos ADD COLUMN image TEXT")
        con.execute("UPDATE photos SET image=json_extract(meta_json,'$.image')")
    if "processed" not in cols:
        con.execute("ALTER TABLE photos ADD COLUMN processed INTEGER DEFAULT 0")
        con.execute("UPDATE photos SET processed=CASE WHEN"
                    " json_extract(meta_json,'$.processed') THEN 1 ELSE 0 END")
    con.execute("CREATE INDEX IF NOT EXISTS photos_processed ON photos(processed, image)")
    con.execute("CREATE INDEX IF NOT EXISTS photos_ts ON photos(ts)")


def iso(ts: datetime) -> str:
    """Fixed-width UTC ISO string so lexical order equals time order."""
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return ts.astimezone(UTC).isoformat(timespec="microseconds")


def parse_ts(s: str) -> datetime:
    ts = datetime.fromisoformat(s)
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def connect(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(db_path, timeout=30)
    con.row_factory = sqlite3.Row
    return con


def init_db(db_path: Path) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = connect(db_path)
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        _migrate(con)
        con.commit()
    finally:
        con.close()


def _state(row: sqlite3.Row) -> PassState:
    return PassState(row["pass_id"], row["start_angle"], row["travelled_deg"],
                     row["last_angle"], parse_ts(row["last_ts"]))


def latest_pass(con: sqlite3.Connection) -> tuple[PassState, datetime] | None:
    """Most recent pass (highest id) and its start time."""
    row = con.execute("SELECT * FROM passes ORDER BY pass_id DESC LIMIT 1").fetchone()
    return (_state(row), parse_ts(row["start_ts"])) if row else None


def save_pass(con: sqlite3.Connection, st: PassState, start_ts: datetime) -> None:
    """Insert a new pass or update the running totals of an existing one."""
    con.execute(
        "INSERT INTO passes(pass_id,start_ts,start_angle,travelled_deg,last_angle,last_ts)"
        " VALUES(?,?,?,?,?,?) ON CONFLICT(pass_id) DO UPDATE SET"
        " start_angle=excluded.start_angle, travelled_deg=excluded.travelled_deg,"
        " last_angle=excluded.last_angle, last_ts=excluded.last_ts",
        (st.pass_id, iso(start_ts), st.start_angle, st.travelled_deg, st.last_angle,
         iso(st.last_ts)))


def pass_at(con: sqlite3.Connection, ts: datetime) -> int | None:
    """Most recent pass that started at or before ts."""
    row = con.execute("SELECT pass_id FROM passes WHERE start_ts <= ?"
                      " ORDER BY start_ts DESC, pass_id DESC LIMIT 1", (iso(ts),)).fetchone()
    return row["pass_id"] if row else None
